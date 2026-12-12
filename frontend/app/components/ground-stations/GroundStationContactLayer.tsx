"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import type {CustomLayerInterface,CustomRenderMethodInput,Map as MapLibreMap} from "maplibre-gl";
import type {MapSession} from "../../domain/types";
import type {ContactLine} from "../../domain/contact";
import {buildContactGeometry,type ContactPlacement} from "../../domain/contact-geometry";
import {usesStreetContrast} from "../../maps/theme";
import {EARTH_RADIUS_KM} from "../../domain/satellite";
import {CONTACT_VERTEX_BODY,CONTACT_FRAGMENT_SOURCE} from "./contact-shaders";

const ID="ground-station-contact-lines";
type Geometry=ReturnType<typeof buildContactGeometry>;
type Report={ready:boolean;vertices:number;error:string|null};
const EMPTY:Report={ready:false,vertices:0,error:null};
function shader(gl:WebGL2RenderingContext,type:number,source:string){
  const s=gl.createShader(type);
  if(!s)throw Error("Cannot allocate contact shader");
  gl.shaderSource(s,source);gl.compileShader(s);
  if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)){const error=gl.getShaderInfoLog(s);gl.deleteShader(s);throw Error(error??"Contact shader failed");}
  return s;
}
function makeProgram(gl:WebGL2RenderingContext,data:CustomRenderMethodInput["shaderData"]){
  const v=shader(gl,gl.VERTEX_SHADER,`#version 300 es
${data.vertexShaderPrelude}
${data.define}
${CONTACT_VERTEX_BODY}`);
  let f:WebGLShader|null=null,p:WebGLProgram|null=null;
  try{
    f=shader(gl,gl.FRAGMENT_SHADER,CONTACT_FRAGMENT_SOURCE);
    p=gl.createProgram();if(!p)throw Error("Cannot allocate contact program");
    gl.attachShader(p,v);gl.attachShader(p,f);gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p)??"Contact program link failed");
    const uniforms=new Map<string,WebGLUniformLocation|null>();
    for(const n of ["u_projection_matrix","u_projection_fallback_matrix","u_projection_tile_mercator_coords","u_projection_clipping_plane","u_projection_transition","u_camera","u_globe","u_street","u_contact_globe_matrix","u_earth_radius_m","u_surface"])uniforms.set(n,gl.getUniformLocation(p,n));
    return {p,vertex:gl.getAttribLocation(p,"a_vertex"),mock:gl.getAttribLocation(p,"a_mock"),u:(name:string)=>uniforms.get(name)??null};
  }catch(e){if(p)gl.deleteProgram(p);throw e;}finally{gl.deleteShader(v);if(f)gl.deleteShader(f);}
}
class ContactLayer implements CustomLayerInterface{
  readonly id=ID;readonly type="custom" as const;readonly renderingMode="3d" as const;
  private map:MapLibreMap|null=null;
  private vao:WebGLVertexArrayObject|null=null;
  private globe:WebGLBuffer|null=null;
  private flat:WebGLBuffer|null=null;
  private programs=new Map<string,ReturnType<typeof makeProgram>>();
  private dirty=true;private failed=false;private signature="";
  constructor(private geometry:Geometry,private report:(status:Report)=>void){}
  private status(next:Report){const signature=JSON.stringify(next);if(signature!==this.signature){this.signature=signature;this.report(next);}}
  update(geometry:Geometry){this.geometry=geometry;this.dirty=true;this.map?.triggerRepaint();}
  onAdd(map:MapLibreMap,gl:WebGL2RenderingContext){
    this.map=map;this.vao=gl.createVertexArray();this.globe=gl.createBuffer();this.flat=gl.createBuffer();
    if(!this.vao||!this.globe||!this.flat){this.onRemove(map,gl);throw Error("Cannot allocate contact buffers");}
    map.triggerRepaint();
  }
  render(gl:WebGL2RenderingContext,args:CustomRenderMethodInput){
    if(this.failed||gl.isContextLost()||!this.map||!this.vao||!this.globe||!this.flat)return;
    const previous={vao:gl.getParameter(gl.VERTEX_ARRAY_BINDING) as WebGLVertexArrayObject|null,
      buffer:gl.getParameter(gl.ARRAY_BUFFER_BINDING) as WebGLBuffer|null,program:gl.getParameter(gl.CURRENT_PROGRAM) as WebGLProgram|null,
      mask:gl.getParameter(gl.DEPTH_WRITEMASK) as boolean,
      srcRgb:gl.getParameter(gl.BLEND_SRC_RGB) as number,dstRgb:gl.getParameter(gl.BLEND_DST_RGB) as number,
      srcAlpha:gl.getParameter(gl.BLEND_SRC_ALPHA) as number,dstAlpha:gl.getParameter(gl.BLEND_DST_ALPHA) as number,
      eqRgb:gl.getParameter(gl.BLEND_EQUATION_RGB) as number,eqAlpha:gl.getParameter(gl.BLEND_EQUATION_ALPHA) as number,
      blend:gl.isEnabled(gl.BLEND),stencil:gl.isEnabled(gl.STENCIL_TEST),cull:gl.isEnabled(gl.CULL_FACE),depth:gl.isEnabled(gl.DEPTH_TEST)};
    try{
      const key=args.shaderData.variantName;
      let s=this.programs.get(key);
      if(!s){s=makeProgram(gl,args.shaderData);this.programs.set(key,s);}
      gl.bindVertexArray(this.vao);
      if(this.dirty){
        gl.bindBuffer(gl.ARRAY_BUFFER,this.globe);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.globe,gl.DYNAMIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,this.flat);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.flat,gl.DYNAMIC_DRAW);this.dirty=false;
      }
      const globe=Boolean(this.map._camera.transform.getClippingPlane());
      const vertices=(globe?this.geometry.globe:this.geometry.flat).length/4;
      gl.useProgram(s.p);
      const p=args.getProjectionData({tileID:{wrap:0,canonical:{x:0,y:0,z:0}},applyGlobeMatrix:true});
      gl.uniformMatrix4fv(s.u("u_projection_matrix"),false,p.mainMatrix);
      gl.uniformMatrix4fv(s.u("u_projection_fallback_matrix"),false,p.fallbackMatrix);
      gl.uniform4f(s.u("u_projection_tile_mercator_coords"),...p.tileMercatorCoords);
      gl.uniform4f(s.u("u_projection_clipping_plane"),...p.clippingPlane);
      gl.uniform1f(s.u("u_projection_transition"),p.projectionTransition);
      const transform=this.map._camera.transform;
      const camera=transform.cameraPosition;
      gl.uniformMatrix4fv(s.u("u_contact_globe_matrix"),false,new Float32Array(transform.modelViewProjectionMatrix));
      gl.uniform1f(s.u("u_earth_radius_m"),EARTH_RADIUS_KM*1000);
      gl.uniform3f(s.u("u_camera"),camera[0],camera[1],camera[2]);
      gl.uniform1f(s.u("u_globe"),globe?1:0);gl.uniform1f(s.u("u_street"),usesStreetContrast(this.map)?1:0);
      // Globe contacts use explicit camera-ray Earth occlusion. Do not compare
      // their orbital depth against the map terrain depth range. Flat projection
      // retains the existing shared depth behavior; previous state is restored.
      const surface=this.geometry.placement==="nadir";
      gl.uniform1f(s.u("u_surface"),surface?1:0);
      if(globe||surface)gl.disable(gl.DEPTH_TEST);
      gl.depthMask(false);gl.disable(gl.STENCIL_TEST);gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND);gl.blendEquation(gl.FUNC_ADD);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
      gl.bindBuffer(gl.ARRAY_BUFFER,globe?this.globe:this.flat);
      gl.enableVertexAttribArray(s.vertex);gl.vertexAttribPointer(s.vertex,3,gl.FLOAT,false,16,0);
      gl.enableVertexAttribArray(s.mock);gl.vertexAttribPointer(s.mock,1,gl.FLOAT,false,16,12);
      gl.drawArrays(gl.LINES,0,vertices);
      const glError=gl.getError();if(glError!==gl.NO_ERROR)throw Error("Contact WebGL error 0x"+glError.toString(16));
      this.status({ready:true,vertices,error:null});
    }catch(error){this.failed=true;this.status({ready:false,vertices:0,error:error instanceof Error?error.message:String(error)});}
    finally{
      gl.bindVertexArray(previous.vao);gl.bindBuffer(gl.ARRAY_BUFFER,previous.buffer);gl.useProgram(previous.program);
      gl.depthMask(previous.mask);gl.blendFuncSeparate(previous.srcRgb,previous.dstRgb,previous.srcAlpha,previous.dstAlpha);
      gl.blendEquationSeparate(previous.eqRgb,previous.eqAlpha);
      for(const [cap,enabled] of [[gl.BLEND,previous.blend],[gl.STENCIL_TEST,previous.stencil],[gl.CULL_FACE,previous.cull],[gl.DEPTH_TEST,previous.depth]] as const){if(enabled)gl.enable(cap);else gl.disable(cap);}
    }
  }
  onRemove(_map:MapLibreMap,gl:WebGL2RenderingContext){
    if(this.vao)gl.deleteVertexArray(this.vao);if(this.globe)gl.deleteBuffer(this.globe);if(this.flat)gl.deleteBuffer(this.flat);
    for(const s of this.programs.values())gl.deleteProgram(s.p);
    this.programs.clear();this.vao=null;this.globe=null;this.flat=null;this.map=null;
  }
}
export function GroundStationContactLayer({mapSession,lines,active,placement}:{mapSession:MapSession|null;lines:ContactLine[];active:boolean;placement:ContactPlacement}){
  const [status,setStatus]=useState<Report>(EMPTY);
  const ref=useRef<ContactLayer|null>(null);
  const geometry=useMemo(()=>active&&mapSession?buildContactGeometry(lines,mapSession.maplibre.EXTENT,placement):null,[active,mapSession,lines,placement]);
  const maxAltitude=useMemo(()=>geometry?.globe.reduce((maximum,value,index)=>index%4===2?Math.max(maximum,value):maximum,0)??0,[geometry]);
  const geometryRef=useRef(geometry);
  useEffect(()=>{geometryRef.current=geometry;if(geometry)ref.current?.update(geometry);},[geometry]);
  useEffect(()=>{
    if(!active||!mapSession||!geometryRef.current)return;
    const map=mapSession.map;
    let live=true;
    const layer=new ContactLayer(geometryRef.current,next=>{if(live)setStatus(next);});
    ref.current=layer;
    try{if(map.getLayer(ID))map.removeLayer(ID);map.addLayer(layer);}
    catch(e){const error=e instanceof Error?e.message:String(e);queueMicrotask(()=>{if(live)setStatus({ready:false,vertices:0,error});});}
    return()=>{live=false;if(ref.current===layer){if(map.getLayer(ID))map.removeLayer(ID);ref.current=null;}};
  },[active,mapSession]);
  return <span hidden={!active||!status.error} className="gs-cone-status" role={active&&status.error?"alert":undefined} data-layer="ground-station-contacts" data-placement={placement} data-ready={active&&status.ready?"true":"false"} data-vertices={active&&lines.length?status.vertices:0} data-links={active?lines.length:0} data-max-altitude-m={active?Math.round(maxAltitude):0}>{active&&status.error?"Contact rendering failed: "+status.error:null}</span>;
}
