// SPDX-License-Identifier: Apache-2.0
import * as THREE from 'three';
import { loadLatviaSnapshot, persistenceMetrics, LATVIA_EVENTS, SNAPSHOT_FILES } from './latviaData.js';
import './latviaEvidence.css';
const CENTER = [56.5571,25.8105];
let state = null;
const byId = id => document.getElementById(id);
function node(tag, text, cls) {
  const el=document.createElement(tag);
  if(text!=null)el.textContent=text;
  if(cls)el.className=cls;
  return el;
}
function drawChart(station, metrics){
  const svg=byId('latvia-chart');
  svg.replaceChildren();
  const ns='http://www.w3.org/2000/svg';
  const add=(tag,attrs,text)=>{
    const el=document.createElementNS(ns,tag);
    for(const [k,v] of Object.entries(attrs))el.setAttribute(k,String(v));
    if(text!=null)el.textContent=text;
    svg.append(el);return el;
  };
  const lo=metrics.min===metrics.max?metrics.min-1:metrics.min, hi=metrics.min===metrics.max?metrics.max+1:metrics.max;
  const x=i=>40+i*271/47, y=v=>98-(v-lo)/(hi-lo)*72;
  add('rect',{x:x(24),y:16,width:x(47)-x(24),height:88,fill:'#c5a869',opacity:'.12'});
  add('line',{x1:x(23),x2:x(23),y1:16,y2:108,stroke:'#8391a8','stroke-dasharray':'3 3'});
  for (const v of [lo,hi]) {
    add('line',{x1:x(0),x2:x(47),y1:y(v),y2:y(v),stroke:'#48566b',opacity:'.65'});
    add('text',{x:34,y:y(v)+3,'text-anchor':'end',fill:'#cbd5e1','font-size':10},v+'');
  }
  add('polyline',{points:station.rows.map((r,i)=>x(i)+','+y(r.value)).join(' '),fill:'none',stroke:'#55d6dd','stroke-width':2.2,'stroke-linejoin':'round'});
  add('line',{x1:x(24),x2:x(47),y1:y(metrics.initial),y2:y(metrics.initial),stroke:'#e4bd6a','stroke-width':2,'stroke-dasharray':'6 4'});
  add('text',{x:40,y:124,fill:'#b8c6d8','font-size':10},'29 Dec');
  add('text',{x:x(24),y:124,fill:'#b8c6d8','font-size':10},'30 Dec');
  add('text',{x:5,y:11,fill:'#b8c6d8','font-size':10},'cm');
  const hoverLine=add('line',{x1:x(0),x2:x(0),y1:16,y2:108,stroke:'#e4bd6a','stroke-width':1,'stroke-dasharray':'2 2',visibility:'hidden'});
  const hoverDot=add('circle',{cx:x(0),cy:y(station.rows[0].value),r:3.5,fill:'#e4bd6a',stroke:'#070b18','stroke-width':1,visibility:'hidden'});
  const tooltip=byId('latvia-chart-tooltip');
  const onMove=ev=>{
    const rect=svg.getBoundingClientRect();
    if(!rect.width)return;
    const svgX=((ev.clientX-rect.left)/rect.width)*320;
    const idx=Math.max(0,Math.min(47,Math.round((svgX-40)*47/271)));
    const row=station.rows[idx];
    const cx=x(idx), cy=y(row.value);
    hoverLine.setAttribute('x1',cx);hoverLine.setAttribute('x2',cx);hoverLine.setAttribute('visibility','visible');
    hoverDot.setAttribute('cx',cx);hoverDot.setAttribute('cy',cy);hoverDot.setAttribute('visibility','visible');
    if(tooltip){
      const role=idx<24?'Init':'Eval';
      const err=idx>=24?` · err ${(metrics.initial-row.value).toFixed(0)} cm`:'';
      tooltip.textContent=`${row.timestamp.replace('T',' ')} · ${row.value} cm (${role}${err})`;
      tooltip.hidden=false;
    }
  };
  const onLeave=()=>{
    hoverLine.setAttribute('visibility','hidden');
    hoverDot.setAttribute('visibility','hidden');
    if(tooltip)tooltip.hidden=true;
  };
  svg.onpointermove=onMove;
  svg.onpointerleave=onLeave;
  svg.setAttribute('aria-label',station.name+' 48 hourly water-level observations in cm and 24-hour persistence comparison');
}
function setStation(station, fly=true){
  if(!state||!station)return;
  state.selected=station;
  byId('latvia-station').value=station.id;
  const m=persistenceMetrics(station.rows);
  byId('latvia-station-title').textContent=station.name+' · '+station.id;
  byId('latvia-coordinate').textContent=station.lat.toFixed(4)+'° N, '+station.lon.toFixed(4)+'° E';
  byId('latvia-observed').textContent=m.min+'–'+m.max+' cm';
  byId('latvia-mae').textContent=m.mae.toFixed(2)+' cm';
  byId('latvia-rmse').textContent=m.rmse.toFixed(2)+' cm';
  byId('latvia-baseline').textContent=m.initial+' cm · '+m.n+' held-out hours';
  drawChart(station,m);
  const tbody=byId('latvia-rows');tbody.replaceChildren();
  for(const [i,row] of station.rows.entries()){
    const tr=node('tr');
    tr.append(node('td',row.timestamp.replace('T',' ')),node('td',String(row.value)),node('td',i<24?'Initialization':'Evaluation'));
    tbody.append(tr);
  }
  for(const marker of state.markers) {
    marker.material.color.setHex(marker.userData.stationId===station.id?0xe4bd6a:0x55d6dd);
    marker.scale.setScalar(marker.userData.stationId===station.id?1.2:0.7);
  }
  if(fly&&state.visible){state.setSpinState(false);state.flyToLatLon(station.lat,station.lon,6.1);}
}
function renderEvents(){
  const container=byId('latvia-events');
  for(const event of LATVIA_EVENTS){
    const card=node('details',null,'latvia-event');card.open=event.id==='EMSR644';
    card.append(node('summary',event.period+' · '+event.title));
    card.append(node('div',event.id+' · '+event.type,'latvia-kicker'),node('p',event.summary));
    const timeline=node('ol',null,'latvia-timeline');
    for(const record of event.timeline){
      const li=node('li');li.append(node('strong',record.date),node('span',record.label));timeline.append(li);
    }
    card.append(timeline,node('p',event.boundary,'latvia-note'));
    const source=node('a','Official Copernicus record');source.href=event.source;source.target='_blank';source.rel='noopener noreferrer';
    const focus=node('button','Focus region');focus.type='button';
    focus.setAttribute('aria-label','Focus '+event.title);
    focus.addEventListener('click',()=>{
      state.setSpinState(false);
      state.flyToLatLon(...event.center,6.8);
      highlightEvent(event.id);
    });
    const actions=node('div',null,'latvia-actions');actions.append(source,focus);
    card.append(actions,node('p',event.attribution,'latvia-note'));
    container.append(card);
  }
}
function highlightEvent(eventId){
  if(!state?.eventRings)return;
  for(const ring of state.eventRings){
    const active=ring.userData.eventId===eventId;
    ring.material.color.setHex(active?0xe4bd6a:0x55d6dd);
    ring.material.opacity=active?0.95:0.45;
    ring.scale.setScalar(active?1.25:1.0);
  }
}
function addEventMarkers(){
  if(!state?.group)return;
  state.eventRings=[];
  for(const ev of LATVIA_EVENTS){
    const pos=state.latLonToVector3(ev.center[0],ev.center[1],5.035);
    const ringGeo=new THREE.RingGeometry(0.032,0.044,32);
    const ringMat=new THREE.MeshBasicMaterial({color:0x55d6dd,side:THREE.DoubleSide,transparent:true,opacity:0.45});
    const ring=new THREE.Mesh(ringGeo,ringMat);
    ring.position.copy(pos);
    ring.lookAt(pos.clone().multiplyScalar(2));
    ring.userData.eventId=ev.id;
    ring.name=`Reference AOI (not derived flood extent): ${ev.id}`;
    state.group.add(ring);
    state.eventRings.push(ring);
  }
  highlightEvent('EMSR644');
}
function downloadEvidenceBundle(){
  if(!state?.stations)return;
  const payload={
    generated_at:new Date().toISOString(),
    qualification:'Research demonstrator only. Observed LVĢMC snapshot (CC0-1.0) and Copernicus EMS reference records. Not an operational warning or flood extent.',
    sha256_manifest:SNAPSHOT_FILES,
    stations:state.stations.map(s=>({
      id:s.id,name:s.name,lat:s.lat,lon:s.lon,
      metrics:persistenceMetrics(s.rows),
      observations:s.rows.map(({timestamp,value})=>({timestamp,value}))
    })),
    historical_events:LATVIA_EVENTS
  };
  const blob=new Blob([JSON.stringify(payload,null,2)],{type:'application/json'});
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;a.download='latvia-evidence-bundle.json';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function addMarkers(stations){
  const group=new THREE.Group();group.name='Latvia public gauge station locations';group.visible=state.visible;
  state.globe.add(group);state.group=group;
  for(const s of stations){
    const mesh=new THREE.Mesh(new THREE.SphereGeometry(.018,12,8),new THREE.MeshBasicMaterial({color:0x55d6dd}));
    mesh.position.copy(state.latLonToVector3(s.lat,s.lon,5.04));
    mesh.userData.stationId=s.id;
    group.add(mesh);state.markers.push(mesh);
  }
  addEventMarkers();
}
async function load(){
  if(state.loading||state.stations)return;
  state.loading=true;
  const status=byId('latvia-status');
  status.textContent='Reading and verifying the archived LVĢMC data…';
  try{
    const stations=await loadLatviaSnapshot();
    state.stations=stations;
    const select=byId('latvia-station');
    select.replaceChildren(...stations.map(s=>{const o=node('option',s.name+' · '+s.id);o.value=s.id;return o;}));
    addMarkers(stations);setStation(stations[0],false);
    select.disabled=false;byId('latvia-gauges').hidden=false;
    status.textContent='96 actual hourly records · 4 source SHA-256 checks passed';
    status.classList.add('latvia-good');
  }catch(e){
    status.textContent='Archived observations unavailable or integrity check failed. No synthetic data substituted. '+e.message;
    byId('latvia-retry').hidden=false;
  }finally{state.loading=false;}
}
export function openLatviaEvidence(){
  if(!state)return;
  state.visible=true;
  state.cleanView();
  state.setSpinState(false);state.flyToLatLon(...CENTER,6.8);
  state.panel.hidden=false;
  document.body.classList.add('latvia-evidence-open');
  byId('btn-toolbar-latvia').setAttribute('aria-expanded','true');
  byId('btn-toolbar-latvia').classList.add('active-btn');
  if(state.group)state.group.visible=true;
  load();
}
export function closeLatviaEvidence(){
  if(!state)return;
  state.visible=false;state.panel.hidden=true;
  document.body.classList.remove('latvia-evidence-open');
  byId('btn-toolbar-latvia').setAttribute('aria-expanded','false');
  byId('btn-toolbar-latvia').classList.remove('active-btn');
  if(state.group)state.group.visible=false;
}
export function initLatviaEvidence(callbacks){
  const panel=byId('latvia-evidence');
  if(!panel||state)return;
  state={...callbacks,panel,visible:false,loading:false,stations:null,markers:[],group:null};
  byId('btn-toolbar-latvia').addEventListener('click',()=>state.visible?closeLatviaEvidence():openLatviaEvidence());
  byId('fly-latvia').addEventListener('click',openLatviaEvidence);
  byId('latvia-close').addEventListener('click',()=>{closeLatviaEvidence();byId('btn-toolbar-latvia').focus();});
  byId('latvia-station').addEventListener('change',e=>setStation(state.stations?.find(s=>s.id===e.target.value)));
  byId('latvia-focus-station').addEventListener('click',()=>setStation(state.selected));
  byId('latvia-download-bundle')?.addEventListener('click',downloadEvidenceBundle);
  byId('latvia-retry').addEventListener('click',()=>{byId('latvia-retry').hidden=true;load();});
  panel.addEventListener('wheel',e=>e.stopPropagation(),{passive:true});
  panel.addEventListener('keydown',e=>{
    if(e.key==='Escape'){e.stopPropagation();closeLatviaEvidence();byId('btn-toolbar-latvia').focus();}
    else e.stopPropagation();
  });
  // Selecting another simulated geographic view closes the separate observed-data panel and markers.
  for(const id of ['fly-global','fly-italy','fly-japan','fly-americas','fly-arctic','fly-antarctic','preset-clean','preset-sar','preset-weather','preset-all','btn-clear-layers','btn-toolbar-cities','btn-toolbar-tour','btn-toolbar-sar','btn-toolbar-aps','btn-toolbar-clouds']){
    byId(id)?.addEventListener('click',closeLatviaEvidence);
  }
  renderEvents();
}
