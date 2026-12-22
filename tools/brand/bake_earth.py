"""Текстуры Земли для frontend/earth.js из пакета three-globe (MIT). Нужны numpy, scipy.
python tools/brand/bake_earth.py <three-globe>/example/img/"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates, gaussian_filter
S = sys.argv[1].rstrip('/') + '/'
O = str(Path(__file__).resolve().parents[2] / 'app/static/globe') + '/'
import os; os.makedirs(O,exist_ok=True)
day=Image.open(S+'earth-blue-marble.jpg').convert('RGB')
n=np.asarray(Image.open(S+'earth-night.jpg').convert('RGB')).astype(float)
l=np.clip(n[...,0]-n[...,2]*.75-6,0,None); l=np.clip(l/110,0,1)**.8*255
lights=Image.fromarray(l.astype('uint8'))
topo=Image.open(S+'earth-topology.png').convert('L'); water=Image.open(S+'earth-water.png').convert('L')
W,H=2048,1024
lon=(np.arange(W)+.5)/W*2*np.pi; lat=np.pi/2-(np.arange(H)+.5)/H*np.pi
LO,LA=np.meshgrid(lon,lat); P=np.stack([np.cos(LA)*np.cos(LO),np.sin(LA)*1.25,np.cos(LA)*np.sin(LO)])
rng=np.random.default_rng(7)
def noise(p,f,vol): return map_coordinates(vol,(p*f+50)%64,order=1,mode='grid-wrap')
vols=[gaussian_filter(rng.standard_normal((64,64,64)),.8,mode='wrap') for _ in range(4)]
vols=[v/v.std() for v in vols]
def fbm(p,f,o,k=0):
    s=0;a=1
    for i in range(o): s=s+a*noise(p,f,vols[(i+k)%4]);f*=2.03;a*=.56
    return s
warp=np.stack([fbm(P,2.2,3,i) for i in range(3)])*.13
c=fbm(P+warp*1.3,7.5,7,1)+.55*fbm(P+warp,3.4,3,2)
band=.25*np.cos(LA*6)+.12*np.cos(LA*2)          # сухие субтропики, облачные тропики и умеренные широты
c=c/c.std()+band*1.6
c=np.clip((c-.1)/2.3,0,1)**1.1*255*np.clip((np.cos(LA)-.12)/.3,0,1)
clouds=Image.fromarray(c.astype('uint8'))
for tag,w in (('4k',4096),('2k',2048)):
    day.resize((w,w//2),Image.LANCZOS).save(O+f'day-{tag}.webp',quality=78,method=6)
    lights.resize((w,w//2),Image.LANCZOS).save(O+f'lights-{tag}.webp',quality=70,method=6)
topo.resize((2048,1024)).save(O+'topo.webp',quality=70,method=6); water.resize((1024,512)).save(O+'water.webp',quality=60,method=6); clouds.save(O+'clouds.webp',quality=60,method=6)
