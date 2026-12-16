"""Generate only fictional assets for testing; no external files or services."""
import json
import math
from pathlib import Path
import subprocess
from PIL import Image,ImageDraw

W,H,FPS,N=640,360,24,144
folder=Path(__file__).resolve().parent/'generated'
folder.mkdir(exist_ok=True)
mark=Image.new('RGBA',(300,160))
d=ImageDraw.Draw(mark)
d.rounded_rectangle((16,18,284,142),radius=22,fill='#17334A')
d.polygon([(36,80),(66,39),(96,80),(66,120)],fill='#75D8BE')
d.polygon([(67,81),(95,55),(122,81),(95,107)],fill='#D9F4F2')
d.text((128,47),'NORTH',font_size=35,fill='white')
d.text((131,92),'STUDIO',font_size=19,fill='#A3DCD2')
mark.save(folder/'correct-logo.png')
keys=[]
for n,shift,angle in [(0,0,0),(36,-23,-4),(72,11,4),(108,19,1),(143,0,0)]:
    a=math.radians(angle)
    q=[[round(341+shift+u*math.cos(a)-v*math.sin(a),3),round(193+v*math.cos(a)+u*math.sin(a),3)] for u,v in [(0,0),(139,0),(139,74),(0,74)]]
    keys.append({'frame':n,'quad':q})
(folder/'track.json').write_text(json.dumps({'width':W,'height':H,'patch':'#c9d7e3','keyframes':keys},indent=2))
cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','6','-af','volume=0.04,afade=t=in:d=0.5,afade=t=out:st=5.5:d=0.5','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac',str(folder/'original.mp4')]
with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
    for n in range(N):
        a,b=next((a,b) for a,b in zip(keys,keys[1:]) if a['frame']<=n<=b['frame'])
        t=(n-a['frame'])/(b['frame']-a['frame'])
        first=[u+(v-u)*t for u,v in zip(a['quad'][0],b['quad'][0])]
        s=round(first[0]-341)
        im=Image.new('RGB',(W,H),'#172F42')
        d=ImageDraw.Draw(im)
        for j in range(11):
            d.rounded_rectangle((108-j*7,84-j*7,531+j*7,338+j*7),radius=65,outline=(49-j,76-j,89-j),width=1)
        d.text((22,24),'SYNTHETIC AVATAR',font_size=13,fill='#A9C8DB')
        d.rounded_rectangle((270+s,42,362+s,143),radius=36,fill='#BE806C')
        d.rounded_rectangle((265+s,38,365+s,82),radius=24,fill='#1A2836')
        d.rectangle((306+s,117,337+s,160),fill='#AE715C')
        d.polygon([(226+s,168),(288+s,145),(344+s,144),(476+s,167),(562+s,360),(142+s,360)],fill='#CBD8E3')
        d.polygon([(285+s,146),(317+s,178),(345+s,146),(356+s,160),(318+s,206),(274+s,159)],fill='#B3C5D3')
        d.line((317+s,206,317+s,360),fill='#AEBFCD',width=2)
        for p in [293,337]:
            d.ellipse((p+s,93,p+s+5,98),fill='#172330')
        d.arc((309+s,106,329+s,123),0,150,fill='#804C42',width=2)
        x,y=first
        d.text((x+13,y+19),'N0R^TT',font_size=25,fill='#415A6E',stroke_width=1)
        d.arc((x+11,y+13,x+122,y+53),12,165,fill='#61798E',width=2)
        proc.stdin.write(im.tobytes())
    proc.stdin.close()
    if proc.wait(): raise SystemExit('ffmpeg failed')
