const diagnostic=location.hash==='#diagnostics'
async function start(){
  if(diagnostic){
    document.title='LifeMap AI · Диагностика'
    await import('./main')
    return
  }
  await import('./product/App')
}
void start()
window.addEventListener('hashchange',()=>{if(diagnostic!==(location.hash==='#diagnostics'))location.reload()})
