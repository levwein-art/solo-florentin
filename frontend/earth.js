// Земля: день, ночные огни, рельеф, блик на воде, облака, атмосфера. Свет задан в координатах камеры,
// поэтому граница дня и ночи всегда стоит красиво, как бы ни повернулась планета.
import { AdditiveBlending, BackSide, Group, Mesh, ShaderMaterial, SphereGeometry, Vector3, LinearMipmapLinearFilter, ClampToEdgeWrapping, RepeatWrapping } from "three";

export const RAD = Math.PI / 180;

export function point(lat, lon, r = 1) {
  const phi = (lon + 180) * RAD, th = (90 - lat) * RAD;
  return new Vector3(-Math.cos(phi) * Math.sin(th), Math.cos(th), Math.sin(phi) * Math.sin(th)).multiplyScalar(r);
}

const VERT = `varying vec2 vUv; varying vec3 vN; varying vec3 vP; varying vec3 vE; varying vec3 vNo;
void main(){ vUv=uv; vN=normalize(normalMatrix*normal); vE=normalize(normalMatrix*normalize(vec3(normal.z,0.,-normal.x)+1e-5)); vNo=vN;
vec4 p=modelViewMatrix*vec4(position,1.); vP=p.xyz; gl_Position=projectionMatrix*p; }`;

const FILM = `vec3 film(vec3 c){ c*=uExp; c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14); return pow(clamp(c,0.,1.),vec3(1./2.2)); }`;

const SURFACE = `uniform sampler2D tDay,tLights,tTopo,tWater,tClouds; uniform vec3 uSun; uniform float uExp,uCloud,uFade; uniform vec2 uTexel;
varying vec2 vUv; varying vec3 vN,vP,vE,vNo; ${FILM}
void main(){
  vec3 V=normalize(-vP), E=normalize(vE), N0=normalize(vN), No=cross(N0,E);
  float hx=texture2D(tTopo,vUv+vec2(uTexel.x,0.)).r-texture2D(tTopo,vUv-vec2(uTexel.x,0.)).r;
  float hy=texture2D(tTopo,vUv+vec2(0.,uTexel.y)).r-texture2D(tTopo,vUv-vec2(0.,uTexel.y)).r;
  vec3 N=normalize(N0-(E*hx+No*hy)*2.6);
  float l0=dot(N0,uSun), l=dot(N,uSun);
  float day=smoothstep(-.12,.3,l0);
  vec3 a=pow(texture2D(tDay,vUv).rgb,vec3(2.2));
  float w=texture2D(tWater,vUv).r;
  float g=dot(a,vec3(.3,.6,.1));
  a=mix(vec3(g),a,1.12); a=mix(a,vec3(g)*vec3(.35,.8,.95)*.75+vec3(0.,.004,.007),w);
  float cs=texture2D(tClouds,vUv+vec2(uCloud+.0035,.003)).r;
  vec3 c=a*max(l,0.)*2.7*(1.-cs*.55)*mix(vec3(1.25,.72,.42),vec3(1.05,1.,.94),smoothstep(0.,.42,l0));
  vec3 H=normalize(uSun+V);
  c+=vec3(1.,.8,.55)*w*pow(max(dot(N0,H),0.),70.)*.55*day;
  c+=a*vec3(.10,.22,.26)*.16;
  float li=texture2D(tLights,vUv).r;
  c+=vec3(1.,.56,.2)*(li*li*2.6+li*.16)*(1.-smoothstep(-.18,.12,l0));
  float f=pow(1.-max(dot(N0,V),0.),3.2);
  c+=vec3(.16,.62,.66)*f*(.08+1.1*smoothstep(-.35,.6,l0));
  gl_FragColor=vec4(film(c)*uFade,1.);
}`;

const CLOUDS = `uniform sampler2D tClouds; uniform vec3 uSun; uniform float uExp,uCloud,uFade; varying vec2 vUv; varying vec3 vN,vP; ${FILM}
void main(){ float c=texture2D(tClouds,vUv+vec2(uCloud,0.)).r; float l=dot(normalize(vN),uSun);
  float d=smoothstep(-.12,.45,l); vec3 k=mix(vec3(1.3,.62,.34),vec3(1.,1.,1.),smoothstep(0.,.4,l))*(d*1.15)+vec3(.012,.03,.035);
  float rim=smoothstep(0.,.28,dot(normalize(vN),normalize(-vP)));
  gl_FragColor=vec4(film(k)*uFade,c*.86*rim*(.12+.88*d)*uFade); }`;

const AIR = `uniform vec3 uSun; uniform float uFade; varying vec3 vN,vP; void main(){
  float e=dot(normalize(vN),normalize(vP)); float a=pow(clamp(e*2.05,0.,1.),6.);
  float s=smoothstep(-.55,.75,dot(normalize(-vN)*-1.,uSun)); vec3 c=mix(vec3(.05,.3,.36),vec3(.42,.84,.86),s);
  gl_FragColor=vec4(c*a*(.1+1.05*s)*uFade,1.); }`;

export function makeEarth(loader, base, big, segments = 128) {
  const q = big ? "4k" : "2k";
  const tex = (f, repeat) => {
    const t = loader.load(base + f);
    t.wrapS = repeat ? RepeatWrapping : ClampToEdgeWrapping; t.minFilter = LinearMipmapLinearFilter; t.anisotropy = 8;
    return t;
  };
  const u = {
    tDay: { value: tex(`day-${q}.webp`) }, tLights: { value: tex(`lights-${q}.webp`) }, tTopo: { value: tex("topo.webp") },
    tWater: { value: tex("water.webp") }, tClouds: { value: tex("clouds.webp", true) },
    uSun: { value: new Vector3(.62, .42, .5).normalize() }, uExp: { value: 1 }, uCloud: { value: 0 }, uFade: { value: 1 },
    uTexel: { value: { x: 1 / 2048, y: 1 / 1024 } },
  };
  const globe = new Group();
  globe.add(new Mesh(new SphereGeometry(1, segments, segments / 2), new ShaderMaterial({ uniforms: u, vertexShader: VERT, fragmentShader: SURFACE })));
  const clouds = new Mesh(new SphereGeometry(1.008, segments, segments / 2),
    new ShaderMaterial({ uniforms: u, vertexShader: VERT, fragmentShader: CLOUDS, transparent: true, depthWrite: false }));
  globe.add(clouds);
  const air = new Mesh(new SphereGeometry(1.13, 96, 48),
    new ShaderMaterial({ uniforms: u, vertexShader: VERT, fragmentShader: AIR, side: BackSide, transparent: true, depthWrite: false, blending: AdditiveBlending }));
  return { globe, air, u };
}
