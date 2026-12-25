"""Render a narrated-by-captions MP4 from a successful Playwright run. Requires Pillow, NumPy and ffmpeg."""
import argparse
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

parser = argparse.ArgumentParser()
parser.add_argument("run", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--ffmpeg", default="ffmpeg")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
happy = args.run / "deal-video-Publish-to-shared-contract"
modified = args.run / "deal-video-Modified-investor-offer"
# Each proof frame is captured immediately after the corresponding UI assertion.
scenes = [
    (happy,"00-create","Founder","Create the startup","SolarLedger helps solar installers manage working capital.",(300,35,1435,760)),
    (happy,"01-publish","Founder","Publish the pitch","The prepared pitch and its documents are ready for the marketplace.",(280,50,1435,857)),
    (happy,"02-discovery","Investor","Discover SolarLedger","The published listing asks for $50,000 in exchange for 10% equity.",(264,215,1000,720)),
    (happy,"03-offer","Investor","Offer $500","A check for 1% of the funding ask earns 1% of the equity offered: 0.1%.",(414,208,1028,690)),
    (modified,"04-review","Alternate offer","Negotiate the equity","In a separate deal, the founder receives the investor’s custom 0.125% offer.",(275,123,1410,438)),
    (happy,"04-review","Founder","Accept the offer","Back in the original deal, the founder accepts $500 for 0.1% equity.",(275,123,1410,438)),
    (happy,"05-chat","Both parties","Agree on reporting","The investor asks for quarterly reports. The founder confirms in the same deal room.",(277,63,1045,530)),
    (happy,"06-contract","Founder and investor","Generate the draft","Both parties confirm the deal. In Contracts, choose Generate contract draft.",(565,204,1420,856)),
    (happy,"07-draft","Both parties","Review the agreement","Draft v1 records the investment, equity and deal conversation.",(563,208,1427,854)),
]
signups=list(args.run.glob("signup-*/signup-role.png"))
if signups:
    scenes.insert(0,(signups[0].parent,"signup-role","Founder","Choose a workspace","A newly registered founder verifies their email and chooses the founder role.",(550,0,1260,710)))

W,H,FPS=1440,810,24
navy=(15,39,72)
font_dir=Path("/System/Library/Fonts/Supplemental")
def font(size,bold=False):
    return ImageFont.truetype(str(font_dir/("Arial Bold.ttf" if bold else "Arial.ttf")),size)
def lines(draw,text,face,width):
    row=""
    for word in text.split():
        nxt=(row+" "+word).strip()
        if row and draw.textlength(nxt,font=face)>width:
            yield row
            row=word
        else:
            row=nxt
    yield row

# Find the matching moment in the role's recording at quarter-second intervals.
# Short action lead-ins use actual Chrome frames. The held proof frames keep financial terms legible.
def lead_frames(root,name,shot):
    if name not in {"03-offer","04-review","05-chat","07-draft"}:
        return []
    role="founder" if name=="04-review" else "investor"
    src=next((root/role).glob("*.webm"))
    def decode(filters, *opts):
        return subprocess.check_output([args.ffmpeg,"-loglevel","error",*opts,"-i",str(src),"-vf",filters,"-f","rawvideo","-pix_fmt","rgb24","-"])
    thumb=np.asarray(shot.resize((96,60)),dtype=np.float32)
    samples=np.frombuffer(decode("fps=4,scale=96:60"),np.uint8).reshape(-1,60,96,3)
    score=np.mean(np.abs(samples.astype(np.float32)-thumb),axis=(1,2,3))
    t=int(score.argmin())/4
    if score.min()>7 or t<1: return []
    data=decode("fps=12,scale=1440:900","-ss",str(t-.5),"-t","0.5")
    return [Image.fromarray(x) for x in np.frombuffer(data,np.uint8).reshape(-1,900,1440,3)]

out=args.output/"CrowdRaise-founder-investor.mp4"
cmd=[args.ffmpeg,"-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-c:v","libx264","-preset","fast","-crf","17","-pix_fmt","yuv420p","-movflags","+faststart",str(out)]
with subprocess.Popen(cmd,stdin=subprocess.PIPE) as enc:
    for n,(root,key,role,title,caption,box) in enumerate(scenes):
        im=Image.open(root/(key+".png")).convert("RGB")
        lead=lead_frames(root,key,im)
        card=Image.new("RGB",(W,H),navy); d=ImageDraw.Draw(card)
        d.text((56,49),"crowdraise.",font=font(35,True),fill="white")
        d.text((58,208),role.upper(),font=font(19,True),fill="#84c9ff")
        y=253
        for line in lines(d,title,font(52,True),380):
            d.text((55,y),line,font=font(52,True),fill="white"); y+=58
        y+=25
        for line in lines(d,caption,font(25),345):
            d.text((58,y),line,font=font(25),fill="#c8d8eb"); y+=34
        d.text((58,722),"PRODUCT WALKTHROUGH",font=font(16,True),fill="#94afcb")
        # Fit the focused region to a light canvas without distorting source UI.
        x1,y1,x2,y2=box
        for k in range(FPS*5):
            frame=card.copy(); draw=ImageDraw.Draw(frame)
            draw.rounded_rectangle((448,52,1397,756),radius=20,fill="#eef3f9")
            image=lead[k//2] if k//2<len(lead) else im
            focus=image.crop((x1,y1,x2,y2))
            scale=min(914/focus.width,664/focus.height)*(0.97+0.03*min(1,k/36))
            size=tuple(max(1,round(v*scale)) for v in focus.size)
            focus=focus.resize(size,Image.Resampling.LANCZOS)
            frame.paste(focus,(923-size[0]//2,404-size[1]//2))
            draw.rectangle((0,803,round(W*(n+k/(5*FPS))/len(scenes)),810),fill="#56b8ff")
            if n==3 and k==60: frame.save(args.output/"preview.jpg",quality=94)
            enc.stdin.write(frame.tobytes())
    enc.stdin.close()
    if enc.wait(): raise SystemExit("MP4 encoding failed")
print(out)
