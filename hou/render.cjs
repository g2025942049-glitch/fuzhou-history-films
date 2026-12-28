const fs=require('node:fs'), os=require('node:os'), path=require('node:path')
const {pathToFileURL}=require('node:url'), {once}=require('node:events')
const {spawn,execFileSync}=require('node:child_process')
const {chromium}=require('playwright-core')
const assets=path.join(__dirname,'assets'), F=24
const clips={wood:72,bust:64,stone:54,inside:108}
const rows=JSON.parse(fs.readFileSync(path.join(__dirname,'timeline.json'),'utf8'))
const opt=k=>process.argv.includes(k)?process.argv[process.argv.indexOf(k)+1]:null
const preview=opt('--preview'), output=path.resolve(opt('--out')||path.join(__dirname,'../build/hou.mp4'))
const cache=path.resolve(opt('--cache')||fs.mkdtempSync(path.join(os.tmpdir(),'hou-')))
const cpus=Math.max(1,Math.min(6,Number(opt('--jobs')||2)))
const ff=(...args)=>execFileSync('ffmpeg',['-nostdin','-y','-loglevel','error',...args],{windowsHide:true})
async function run(){
 fs.mkdirSync(cache,{recursive:true})
 if(preview)fs.mkdirSync(preview,{recursive:true})
 const dir=fs.readdirSync(assets).filter(f=>/\.(jpg|png)$/.test(f))
 const geo=JSON.parse(fs.readFileSync(path.join(__dirname,'land.geojson'),'utf8'))
 for(const key of Object.keys(clips))ff('-i',path.join(assets,key+'.mp4'),'-q:v','2',path.join(cache,key+'%03d.jpg'))
 const bin=process.env.CHROMIUM_PATH
 const browser=await chromium.launch({...(bin?{executablePath:bin}: {channel:'msedge'}),args:['--allow-file-access-from-files','--disable-gpu','--mute-audio']})
 const selected=opt('--only')?.split(',')
 const queue=rows.filter(r=>!selected||selected.includes(r.no))
 async function worker(){
  const p=await browser.newPage()
  p.on('pageerror',e=>{throw e})
  await p.route(/^https?:/,r=>r.abort())
  await p.goto(pathToFileURL(path.join(__dirname,'scenes.html')).href)
  await p.evaluate(async ([names,geo])=>{
    await window.init(names,{},geo)
    for(const name of names)if(!asset(name.split('.')[0]))throw new Error(name)
    window.setupPublic()
  },[dir,geo])
  while(queue.length){
   const {no,frames,visuals,cues}=queue.shift()
   const file=path.join(cache,no+'.mp4')
   if(!preview&&fs.existsSync(file))continue
   let proc,exit
   if(!preview){
    proc=spawn('ffmpeg',['-nostdin','-y','-v','error','-f','image2pipe','-framerate',String(F),'-vcodec','mjpeg','-i','pipe:0','-an','-c:v','libx264','-preset','veryfast','-crf','21','-maxrate','1230k','-bufsize','2150k','-pix_fmt','yuv420p','-threads','3',file+'.tmp.mp4'],{stdio:['pipe','ignore','inherit'],windowsHide:true})
    exit=once(proc,'exit')
   }
   try{
    const total=visuals.reduce((s,r)=>s+r[3],0)
    let sum=0,left=0
    for(const [pos,[id,a,b,w]] of visuals.entries()){
     sum+=w;const right=Math.round(frames*sum/total),count=right-left
     const indices=preview?[.25,.75].map(u=>Math.floor(count*u)):Array.from({length:count},(_,j)=>j)
     for(const j of indices){
      const sec=(left+j)/F,caption=cues.find(([l,r])=>sec>=l&&sec<r)?.[2]||''
      const live=Object.hasOwn(clips,id)?fs.readFileSync(path.join(cache,id+String(1+Math.floor(clips[id]*j/count)).padStart(3,'0')+'.jpg'),'base64'):null
      const jpg=Buffer.from(await p.evaluate(o=>window.publicFrame(o),{id,t:a+(b-a)*j/count,caption,live}),'base64')
      if(preview)fs.writeFileSync(path.join(preview,no+'-'+pos+'-'+(j>count*.5?1:0)+'.jpg'),jpg)
      else if(!proc.stdin.write(jpg))await once(proc.stdin,'drain')
     }
     left=right
    }
   }finally{if(proc)proc.stdin.end()}
   if(proc){if((await exit)[0]!==0)throw new Error('Encoding failed: '+no);fs.renameSync(file+'.tmp.mp4',file)}
   console.log(no,frames)
  }
  await p.close()
 }
 try{await Promise.all(Array.from({length:cpus},worker))}finally{await browser.close()}
 if(!preview&&!selected){
  const seq=path.join(cache,'sequence.txt')
  fs.writeFileSync(seq,rows.map(r=>"file '"+r.no+".mp4'\n").join(''))
  fs.mkdirSync(path.dirname(output),{recursive:true})
  ff('-f','concat','-safe','1','-i',seq,'-map','0:v:0','-an','-map_metadata','-1','-c:v','copy','-movflags','+faststart',output)
 }
 if(!opt('--cache'))fs.rmSync(cache,{recursive:true,force:true})
}
run().catch(e=>{console.error(e);process.exitCode=1})
