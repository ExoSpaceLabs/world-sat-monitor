import type {StationSourceMetadata} from "../../domain/ground-station";

// Provider strings are untrusted: no HTML insertion or non-HTTP link schemes.
function safeLink(value:unknown):string|null{
  if(typeof value!=="string")return null;
  try{const u=new URL(value);return u.protocol==="https:"||u.protocol==="http:"?u.href:null;}catch{return null;}
}
function text(value:unknown):string|null{return typeof value==="string"&&value.trim()?value:null;}
export function CatalogueSourceDetails({source,fetchedAt}:{source?:StationSourceMetadata;fetchedAt?:string|null}){
  const metadata=source?.provider_metadata;
  const url=safeLink(source?.source_url);
  const licenceUrl=safeLink(metadata?.licence_url)??safeLink(metadata?.licence_source);
  const licence=text(metadata?.data_licence);
  const attribution=text(metadata?.attribution);
  const transformations=text(metadata?.transformations);
  const antenna=metadata?.antenna;
  return <div className="gs-source-details">
    {source?.network&&<small>Network: {source.network}</small>}
    {source?.operator&&<small>Operator: {source.operator}</small>}
    <small>Provider status: {source?.operational_status??"Not specified"} (not local activation)</small>
    {fetchedAt&&<small>Retrieved: {fetchedAt}</small>}
    {source?.source_version&&<small>Source version: {source.source_version}</small>}
    {attribution&&<small>{attribution}</small>}
    {url&&<a href={url} target="_blank" rel="noopener noreferrer">Source record</a>}
    {licence&&(licenceUrl?<a href={licenceUrl} target="_blank" rel="noopener noreferrer">{licence}</a>:<small>{licence}</small>)}
    {transformations&&<small>Transformations: {transformations}</small>}
    {antenna!==undefined&&<details><summary>Reported antenna metadata</summary><pre>{JSON.stringify(antenna,null,2)}</pre></details>}
  </div>;
}
