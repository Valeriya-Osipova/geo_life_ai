"""One-off Places experiment. Optional pyarrow, never read full parquet files."""
import io
import xml.etree.ElementTree as ET
from pathlib import Path
import httpx

BASE="https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/"
PREFIX="release/2026-12-16.0/theme=places/type=place/"
CACHE=Path("data/places06")


class RangeReader(io.RawIOBase):
    def __init__(self,client,url,size,cache,budget):
        self.client,self.url,self.size,self.cache,self.budget=client,url,size,cache,budget
        self.pos=0

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self,offset,whence=0):
        self.pos=[0,self.pos,self.size][whence]+offset
        return self.pos

    def read(self,n=-1):
        start=self.pos
        end=min(start+n,self.size) if n>=0 else self.size
        if end<=start: return b""
        dest=self.cache/f"{start}-{end}"
        if not dest.exists():
            if sum(p.stat().st_size for p in self.cache.parent.glob("*/*"))+end-start>self.budget:
                raise ValueError("pilot traffic budget")
            with self.client.stream("GET",self.url,headers={"Range":f"bytes={start}-{end-1}"}) as r:
                if r.status_code!=206 or r.headers.get("content-range")!=f"bytes {start}-{end-1}/{self.size}":
                    raise IOError(f"Range unavailable {r.status_code}")
                data=r.read()
                if len(data)!=end-start: raise IOError("partial range")
                dest.write_bytes(data)
        data=dest.read_bytes()
        if len(data)!=end-start: raise IOError("bad cached range")
        self.pos=end
        return data


def scan(client):
    import pyarrow.parquet as pq
    xml=ET.fromstring(client.get(BASE,params={"list-type":2,"prefix":PREFIX}).raise_for_status().content)
    for item in xml.findall("{*}Contents"):
        key=item.findtext("{*}Key")
        cache=CACHE/Path(key).name
        cache.mkdir(parents=True,exist_ok=True)
        reader=RangeReader(client,BASE+key,int(item.findtext("{*}Size")),cache,64<<20)
        file=pq.ParquetFile(reader,pre_buffer=False)
        for i in range(file.num_row_groups):
            group=file.metadata.row_group(i)
            columns={group.column(j).path_in_schema:group.column(j) for j in range(group.num_columns)}
            if (columns["bbox.xmin"].statistics.min>30.53 or columns["bbox.xmax"].statistics.max<30.21
                or columns["bbox.ymin"].statistics.min>60.07 or columns["bbox.ymax"].statistics.max<59.89):
                continue
            yield file,i


WINDOWS={"spb":(30.32,59.925,30.36,59.945),"murino":(30.41,60.04,30.46,60.067),
         "kudrovo":(30.49,59.895,30.525,59.925)}


def sample():
    import json
    result=[]
    fields=["bbox.xmin","bbox.ymin","taxonomy.primary","names.primary","operating_status",
            "sources.list.element.dataset","sources.list.element.license","sources.list.element.update_time"]
    with httpx.Client(timeout=20) as client:
        for file,i in scan(client):
            print(i,flush=True)
            for j,row in enumerate(file.read_row_group(i,columns=fields,use_threads=False).to_pylist()):
                x,y=row["bbox"]["xmin"],row["bbox"]["ymin"]
                for area,(a,b,c,d) in WINDOWS.items():
                    if a<=x<=c and b<=y<=d:
                        result.append(dict(area=area,group=i,row=j,**row))
    Path("data/places06.json").write_text(json.dumps(result,default=str))
    print(len(result))


if __name__=="__main__":
    sample()
