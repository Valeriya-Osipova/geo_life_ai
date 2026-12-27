"""Sequential API route checks. Distances are cross-checked, times are not field observations."""
import csv
from time import perf_counter

import httpx
from pyproj import Geod

PAIRS={
    "Центральный":[
        (30.3493,59.9325,30.3231,59.9361),
        (30.3380,59.9339,30.3494,59.9434),
        (30.3380,59.9339,30.3415,59.9329),
        (30.3493,59.9325,30.3602,59.9314),
        (30.3231,59.9361,30.3361,59.9338),
        (30.3323,59.9417,30.3494,59.9434),
        (30.3503,59.9364,30.3304,59.9288)],
    "Приморский":[
        (30.2466,60.008,30.2528,60.0120),
        (30.2402,60.0046,30.2599,60.0061),
        (30.2466,60.008,30.2599,60.0061),
        (30.2402,60.0046,30.2528,60.0120),
        (30.2946,59.985,30.303,59.990),
        (30.253,60.016,30.269,60.018),
        (30.2108,59.9878,30.2246,59.991)],
    "округ Купчино":[
        (30.3654,59.859,30.381,59.866),
        (30.367,59.864,30.383,59.867),
        (30.367,59.864,30.381,59.866),
        (30.3654,59.859,30.373,59.868),
        (30.372,59.871,30.379,59.863),
        (30.383,59.867,30.368,59.861),
        (30.377,59.857,30.37,59.865)],
    "Мурино":[
        (30.428,60.054,30.443,60.052),
        (30.430,60.048,30.437,60.060),
        (30.428,60.054,30.441,60.050),
        (30.430,60.048,30.443,60.052),
        (30.441,60.052,30.453,60.055),
        (30.432,60.057,30.426,60.048),
        (30.437,60.060,30.431,60.051)],
    "Кудрово":[
        (30.509,59.908,30.508,59.914),
        (30.512,59.908,30.515,59.903),
        (30.512,59.908,30.508,59.914),
        (30.516,59.905,30.510,59.900),
        (30.511,59.915,30.519,59.918),
        (30.509,59.908,30.515,59.903),
        (30.507,59.917,30.514,59.909)],
    "Нева":[(30.312,59.941,30.302,59.945),(30.329,59.947,30.326,59.955)]
}


def run(output="data/routes.csv"):
    geod=Geod(ellps="WGS84")
    with httpx.Client(timeout=60,trust_env=False) as client, open(output,"w",newline="") as out:
        writer=csv.writer(out)
        writer.writerow("area lon1 lat1 lon2 lat2 status direct_m route_m min bridges tunnels snap_a snap_b error_m ms".split())
        for district,pairs in PAIRS.items():
            for pair in pairs:
                start=perf_counter()
                response=client.get("http://127.0.0.1:8000/api/route",params=dict(zip(
                    ("lon1","lat1","lon2","lat2"),pair)))
                elapsed=round(1000*(perf_counter()-start),1)
                response.raise_for_status()
                result=response.json()
                direct=geod.inv(*pair)[2]
                row=[district,*pair,result["status"],round(direct)]
                if result["status"]=="VALID":
                    shape=result["geometry"]["coordinates"]
                    length=geod.line_length(*zip(*shape))
                    error=abs(length-result["distance_m"])
                    assert result["distance_m"]>=direct*.998 and error<max(1,length*.002)
                    row.extend([result["distance_m"],result["minutes"],result["bridge_segments"],
                                result["tunnel_segments"],*result["snap_m"],round(error,2)])
                else:
                    row.extend([""]*7)
                writer.writerow([*row,elapsed])
                print(*row,elapsed,flush=True)


if __name__=="__main__":
    run()
