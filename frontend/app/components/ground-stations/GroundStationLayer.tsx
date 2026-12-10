"use client";
import {useEffect} from "react";
import type {GroundStation} from "../../domain/ground-station";
import type {MapSession} from "../../domain/types";

export function GroundStationLayer({mapSession,stations,visible,names}:{mapSession:MapSession|null;stations:GroundStation[];visible:boolean;names:boolean}) {
  const map=mapSession?.map, Marker=mapSession?.maplibre.Marker;
  useEffect(()=>{
    if (!map || !Marker || !visible) return;
    const markers=stations.filter(station=>station.enabled).map(station=>{
      const element=document.createElement("div");
      element.className="ground-station-marker";
      element.dataset.stationId=String(station.id);
      element.setAttribute("aria-label",`Ground station ${station.name}`);
      element.title=station.name;
      const symbol=document.createElement("span");
      symbol.className="ground-station-symbol";
      element.append(symbol);
      if(names){
        const label=document.createElement("span");
        label.className="ground-station-name";
        label.textContent=station.name;
        element.append(label);
      }
      return new Marker({element,anchor:"center",opacity:1,opacityWhenCovered:0})
        .setLngLat([station.longitude_deg,station.latitude_deg]).addTo(map);
    });
    return ()=>{for(const marker of markers) marker.remove();};
  },[map,Marker,stations,visible,names]);
  return null;
}
