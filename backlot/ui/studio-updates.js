import {requestJSON} from './studio-http.js';
const $=selector=>document.querySelector(selector);
const node=(tag,text='')=>{const element=document.createElement(tag);element.textContent=text;return element;};
const link=(url,label)=>{const element=node('a',label);element.href=url;return element;};
const notice=message=>{const element=$('#notice');if(element)element.textContent=message||'';};
const api=(path,data)=>requestJSON('/api/studio/'+path,data);
function remoteDocumentButton(identifier,revision,filename,panel,offline=false){
  const button=node('button',(offline?'Leer copia guardada de ':'Leer ')+filename+(offline?'':' en el panel'));button.type='button';
  const detail=node('div','');
  button.onclick=async()=>{
    button.disabled=true;detail.replaceChildren(node('p','Leyendo documento oficial…'));
    try{
      const result=await api('updates/document?'+new URLSearchParams({identifier,revision,filename,offline:String(offline)}));
      const content=node('pre',result.text);content.dataset.updateDocumentText='true';
      detail.replaceChildren(node('p',result.note),node('p','Revisión: '+result.remote_revision+' · SHA-256 del documento: '+result.sha256),content);
      detail.append(node('p',(result.retrieval==='offline_cache'?'Copia guardada · Sin consulta de red':'Consulta online')+' · Obtenido: '+result.checked_at));
      if(result.cache_warning)detail.append(node('p',result.cache_warning));
    }catch(error){detail.replaceChildren(node('p',error.message));}finally{button.disabled=false;}
  };
  panel.append(button,detail);
}
async function showCachedUpdateDocuments(identifier,detail,offset=0){
  detail.querySelector('[data-cached-update-documents]')?.remove();
  const panel=node('div','');panel.dataset.cachedUpdateDocuments='true';detail.append(panel);
  try{
    const result=await api('updates/documents?'+new URLSearchParams({identifier,offset:String(offset),limit:'10'}));
    panel.append(node('p',result.note));
    for(const row of result.rows){const item=node('div','');item.append(node('p',row.filename+' · Revisión: '+row.remote_revision+' · Obtenido: '+row.checked_at));remoteDocumentButton(identifier,row.remote_revision,row.filename,item,true);panel.append(item);}
    if(!result.rows.length)panel.append(node('p','No hay documentos guardados para este modelo en esta página.'));
    if(result.invalid_records)panel.append(node('p','Copias inválidas omitidas: '+result.invalid_records));
    if(offset>0){const prev=node('button','Documentos anteriores');prev.onclick=()=>showCachedUpdateDocuments(identifier,detail,Math.max(0,offset-10));panel.append(prev);}
    if(result.next_offset!==null){const next=node('button','Más documentos guardados');next.onclick=()=>showCachedUpdateDocuments(identifier,detail,result.next_offset);panel.append(next);}
  }catch(error){panel.replaceChildren(node('p',error.message));}
}
function watchCandidateDownload(job,box){
  const labels={queued:'En cola',checking:'Comprobando plan y destino',downloading:'Descargando candidato',verifying:'Verificando SHA-256',candidate_ready:'Candidato descargado y verificado; modelo actual sin cambios',failed:'Descarga fallida',cancelled:'Descarga cancelada; parcial conservado',partial_discarded:'Parcial descartado',interrupted:'Descarga interrumpida al reiniciar; reanudación pendiente',historical_candidate_ready:'Descarga terminada en el historial; archivo pendiente de nueva comprobación'};
  box.replaceChildren(node('p',labels[job.status]||job.status),node('p',(job.bytes_present||0)+' / '+(job.expected_bytes??'—')+' bytes'),node('p',job.message||job.note));
  if(job.historical&&job.message)box.append(node('p',job.note));
  if(job.history_warning)box.append(node('p',job.history_warning));
  const pending=['queued','checking','downloading','verifying'].includes(job.status);
  if(pending){const cancel=node('button','Cancelar descarga');cancel.onclick=async()=>{try{await api('updates/downloads/'+job.job_id+'/cancel',{});}catch(error){notice(error.message);}};box.append(cancel);
    setTimeout(async()=>{if(!box.isConnected)return;try{watchCandidateDownload(await api('updates/downloads/'+job.job_id),box);}catch(error){box.replaceChildren(node('p',error.message));}},1000);
  }else if(['failed','cancelled','interrupted','historical_candidate_ready'].includes(job.status)){
    const resume=node('button','Reanudar trabajo guardado');resume.onclick=async()=>{resume.disabled=true;try{watchCandidateDownload(await api('updates/downloads/'+job.job_id+'/resume',{}),box);}catch(error){box.append(node('p',error.message));resume.disabled=false;}};box.append(resume);
    if(job.status==='historical_candidate_ready')return;
    const discard=node('button','Descartar solo el parcial');discard.onclick=async()=>{discard.disabled=true;try{watchCandidateDownload(await api('updates/downloads/'+job.job_id+'/discard-partial',{}),box);}catch(error){box.append(node('p',error.message));discard.disabled=false;}};box.append(discard);
  }
}
function updateImpactButton(identifier,file,line){
  const button=node('button','Revisar impacto del archivo');button.type='button';
  button.onclick=async()=>{button.disabled=true;line.querySelector('[data-update-impact]')?.remove();
    const panel=node('div','');panel.dataset.updateImpact='true';line.append(panel);
    try{const report=await api('updates/impact?'+new URLSearchParams({identifier,index:String(file.index)}));
      panel.append(node('p',report.family_count+' familias relacionadas por el catálogo'),node('p',report.note));
      for(const family of report.families){const item=node('details','');item.append(node('summary',family.title+' · '+family.backend),node('p','Dependencias declaradas: '+(family.required_modules.join(', ')||'Consultar nodos y workflow compatible')),node('pre',JSON.stringify(family.declared_configuration,null,2)),node('p',family.companion_file_count+' archivos acompañantes; se muestran hasta veinte.'));
        for(const companion of family.companion_files)item.append(node('p',companion.destination));panel.append(item);}
    }catch(error){panel.replaceChildren(node('p',error.message));}finally{button.disabled=false;}};
  return button;
}
function remoteFileCheckButton(identifier,file,line){
  const button=node('button','Comparar archivo con revisión remota actual');button.type='button';
  button.onclick=async()=>{
    button.disabled=true;
    line.querySelector('[data-remote-file-check]')?.remove();
    try{
      const result=await api('updates/remote-file-check?identifier='+encodeURIComponent(identifier)+'&index='+file.index);
      const labels={remote_matches_catalog:'El archivo remoto coincide con el catálogo',remote_differs_from_catalog:'El archivo remoto difiere del catálogo',missing_at_remote_revision:'El archivo no figura en esa revisión remota',remote_comparison_inconclusive:'Metadatos insuficientes para confirmar coincidencia'};
      const panel=node('div','');panel.dataset.remoteFileCheck='true';
      panel.append(node('p',labels[result.status]||result.status),node('p','Revisión consultada: '+result.remote_revision));
      if(result.remote_bytes!==null&&result.remote_bytes!==undefined)panel.append(node('p','Tamaño remoto: '+result.remote_bytes+' bytes'));
      if(result.remote_sha256)panel.append(node('p','SHA-256 remoto: '+result.remote_sha256));
      if(result.license_review){
        const review=result.license_review;
        panel.append(node('p','Licencia declarada: '+(review.declared.join(', ')||'sin metadatos suficientes')+' · Uso comercial y condiciones de coste pendientes de revisión.'));
        for(const url of [review.model_card_url,...review.license_file_urls]){const link=node('a','Consultar evidencia en la revisión');link.href=url;link.target='_blank';link.rel='noopener noreferrer';panel.append(link,node('br',''));}
        for(const url of [review.model_card_url,...review.license_file_urls])remoteDocumentButton(identifier,result.remote_revision,url.split('/').pop(),panel);
      }
      if(result.compatibility_review)panel.append(node('p','Compatibilidad: '+result.compatibility_review.reason));
      if(result.access_review)panel.append(node('p','Acceso sujeto a autorización: '+String(result.access_review.gated)+' · Privado: '+String(result.access_review.private)));
      const planButton=node('button','Preparar plan de candidato separado');planButton.type='button';
      const planDetail=node('div','');
      planButton.onclick=async()=>{planButton.disabled=true;try{
        const plan=await api('updates/plan?'+new URLSearchParams({identifier,index:String(file.index),revision:result.remote_revision}));
        const statuses={candidate_plan_prepared:'Plan preparado; comprobaciones pendientes',catalog_content_unchanged:'Sin cambio de contenido respecto al catálogo',blocked_missing_remote_file:'Plan bloqueado: archivo remoto ausente',blocked_insufficient_remote_metadata:'Plan bloqueado: faltan hash o tamaño remotos'};
        planDetail.replaceChildren(node('p',statuses[plan.status]||plan.status),node('p',plan.note));
        if(plan.candidate){planDetail.append(node('p','Ruta actual conservada: '+plan.original_destination),node('p','Candidato propuesto: '+plan.candidate.destination),node('p','Espacio adicional mínimo: '+plan.additional_storage_bytes_at_least+' bytes · espacio libre sin comprobar'),node('pre',plan.pending_checks.join('\n')));
          const verify=node('button','Comprobar SHA-256 del candidato');verify.type='button';const verification=node('div','');
          verify.onclick=async()=>{verify.disabled=true;verification.replaceChildren(node('p','Leyendo candidato…'));try{
            const checked=await api('updates/candidate-check?'+new URLSearchParams({identifier,index:String(file.index),revision:result.remote_revision}));
            const labels={candidate_matches_remote:'El candidato coincide con la revisión remota',candidate_differs_remote:'El candidato difiere de la revisión remota',not_checked_no_candidate:'No hay candidato verificable',missing_or_link:'Candidato ausente o enlace',unavailable_on_this_host:'Ruta no disponible en este equipo',changed_during_check:'El candidato cambió durante la lectura',candidate_parent_is_link:'La ruta del candidato contiene un enlace'};
            verification.replaceChildren(node('p',labels[checked.status]||checked.status),node('p',checked.bytes_read+' bytes leídos'),node('p',checked.note));
          }catch(error){verification.replaceChildren(node('p',error.message));}finally{verify.disabled=false;}};
          const spaceButton=node('button','Comprobar espacio para el candidato');spaceButton.type='button';const spaceDetail=node('div','');
          spaceButton.onclick=async()=>{spaceButton.disabled=true;try{
            const space=await api('updates/candidate-space?'+new URLSearchParams({identifier,index:String(file.index),revision:result.remote_revision}));
            const labels={space_available_for_candidate:'Espacio disponible para la copia del candidato',insufficient_space:'Espacio insuficiente para el candidato',unavailable_on_this_host:'Ruta no disponible en este equipo',destination_directory_unavailable:'Carpeta de destino no disponible',candidate_parent_is_link:'La ruta contiene un enlace',candidate_parent_not_directory:'La ruta contiene un archivo en lugar de carpeta',disk_space_unreadable:'No se pudo medir el espacio',not_checked_no_candidate:'No hay candidato verificable'};
            spaceDetail.replaceChildren(node('p',labels[space.status]||space.status),node('p',space.note));
            if(space.free_space_verified)spaceDetail.append(node('p','Libre: '+space.free_bytes+' bytes · mínimo del candidato: '+space.required_bytes+' bytes · Medido: '+space.checked_at),node('p','Carpeta medida: '+space.measured_path));
          }catch(error){spaceDetail.replaceChildren(node('p',error.message));}finally{spaceButton.disabled=false;}};
          const download=node('button','Descargar/reanudar candidato separado');download.type='button';const downloadBox=node('div','');
          download.onclick=async()=>{download.disabled=true;try{const job=await api('updates/downloads',{identifier,index:file.index,revision:result.remote_revision,expected_sha256:plan.candidate.sha256});watchCandidateDownload(job,downloadBox);}catch(error){downloadBox.replaceChildren(node('p',error.message));}finally{download.disabled=false;}};
          const jobs=node('button','Ver descargas de este candidato');jobs.type='button';jobs.onclick=async()=>{try{const list=await api('updates/downloads?'+new URLSearchParams({identifier,index:String(file.index),revision:result.remote_revision}));downloadBox.replaceChildren(node('p',list.note));if(list.history_warning)downloadBox.append(node('p',list.history_warning));for(const job of list.rows){const item=node('div','');downloadBox.append(item);watchCandidateDownload(job,item);}}catch(error){downloadBox.replaceChildren(node('p',error.message));}};
          planDetail.append(spaceButton,spaceDetail,verify,verification,download,jobs,downloadBox);
        }
      }catch(error){planDetail.replaceChildren(node('p',error.message));}finally{planButton.disabled=false;}};
      panel.append(node('p',result.note),planButton,planDetail);line.append(panel);
    }catch(error){notice(error.message);}finally{button.disabled=false;}
  };
  return button;
}
async function showUpdateFiles(identifier,detail,offset){try{const report=await api('updates/files?identifier='+encodeURIComponent(identifier)+'&offset='+offset+'&limit=10');detail.querySelector('[data-update-files]')?.remove();const panel=node('div','');panel.dataset.updateFiles='true';panel.append(node('p',report.note));for(const file of report.rows){const line=node('div','');line.append(node('p',file.filename+' · '+file.destination));const button=node('button','Comprobar SHA-256 local');button.type='button';button.onclick=async()=>{button.disabled=true;button.textContent='Leyendo archivo…';try{const result=await api('updates/local-check?identifier='+encodeURIComponent(identifier)+'&index='+file.index);line.querySelector('[data-local-check]')?.remove();const status=node('p',result.status+' · '+result.bytes_read+' bytes leídos'+(result.note?' · '+result.note:''));status.dataset.localCheck='true';line.append(status);}catch(error){notice(error.message);}finally{button.disabled=false;button.textContent='Comprobar SHA-256 local';}};line.append(button,updateImpactButton(identifier,file,line),remoteFileCheckButton(identifier,file,line));panel.append(line);}if(offset>0){const prev=node('button','Archivos anteriores');prev.onclick=()=>showUpdateFiles(identifier,detail,Math.max(0,offset-10));panel.append(prev);}if(report.next_offset!==null){const next=node('button','Más archivos');next.onclick=()=>showUpdateFiles(identifier,detail,report.next_offset);panel.append(next);}detail.append(panel);}catch(error){notice(error.message);}}
function applicationVersionButton(identifier,detail,online){
  const button=node('button',online?'Comparar versión instalada':'Ver versión local sin consulta remota');button.type='button';
  button.onclick=async()=>{button.disabled=true;detail.querySelector('[data-application-version]')?.remove();const panel=node('div','');panel.dataset.applicationVersion='true';detail.append(panel);
    try{const report=await api('updates/application-version',{identifier,online});
      const labels={update_available:'Hay una versión estable posterior',versions_match:'La versión instalada coincide con el release consultado',local_newer_than_release:'La versión local es posterior al release consultado',local_version_checked:'Versión local comprobada; sin consulta remota',local_unavailable:'Configura primero el ejecutable local',version_probe_failed:'No se pudo obtener la versión local',local_version_unrecognized:'Versión local no reconocida; revisión manual',executable_changed_during_probe:'El ejecutable cambió durante la consulta',remote_unavailable:'Consulta remota no disponible; se conserva la versión local',comparison_inconclusive:'Versiones no comparables automáticamente',release_review_required:'Versión local obtenida; releases requieren revisión manual'};
      panel.replaceChildren(node('p',labels[report.status]||report.status),node('p','Local: '+(report.local_version||'desconocida')+' · Release: '+(report.latest_version||'sin consultar')),node('p',report.note));if(report.history_warning)panel.append(node('p',report.history_warning));
    }catch(error){panel.replaceChildren(node('p',error.message));}finally{button.disabled=false;}};
  return button;
}
function applicationVersionHistoryButton(identifier,detail){
  const button=node('button','Ver historial de versiones');button.type='button';
  button.onclick=async()=>{button.disabled=true;detail.querySelector('[data-application-version-history]')?.remove();const panel=node('div','');panel.dataset.applicationVersionHistory='true';detail.append(panel);
    try{const report=await api('updates/application-version-history?'+new URLSearchParams({identifier}));panel.append(node('p',report.note));
      const states={not_recorded:'Sin huella del ejecutable',configuration_changed:'La ruta configurada cambió',metadata_match:'Metadatos coincidentes; versión actual sin verificar',metadata_changed:'El ejecutable cambió',unavailable:'El ejecutable no está disponible'};
      for(const row of report.rows)panel.append(node('p','Consulta histórica: '+row.checked_at+' · Local: '+(row.local_version||'desconocida')+' · Release entonces: '+(row.latest_version||'no consultado')),node('p',row.local_executable||'Sin ruta registrada'),node('p',states[row.executable_state]||row.executable_state));
      if(!report.rows.length)panel.append(node('p','Todavía no hay comprobaciones guardadas.'));
    }catch(error){panel.replaceChildren(node('p',error.message));}finally{button.disabled=false;}};
  return button;
}
function mediaVersionsButton(detail){
  const button=node('button','Comparar FFmpeg y FFprobe locales');button.type='button';
  button.onclick=async()=>{button.disabled=true;detail.querySelector('[data-media-versions]')?.remove();const panel=node('div','');panel.dataset.mediaVersions='true';detail.append(panel);
    try{const report=await api('updates/media-versions',{});const labels={version_labels_match:'Identificadores de versión coincidentes; compatibilidad sin verificar',same_release_different_labels:'Misma versión base con identificadores de compilación diferentes',version_mismatch:'FFmpeg y FFprobe tienen versiones diferentes',build_labels_differ:'Identificadores de desarrollo diferentes; revisar compilaciones',media_versions_inconclusive:'No se pudieron comprobar ambas versiones'};
      panel.append(node('p',labels[report.status]||report.status),node('p',report.note));
      for(const app of report.applications){panel.append(node('p',app.id+': '+(app.local_version||'sin versión comprobada')));if(app.history_warning)panel.append(node('p',app.history_warning));}
    }catch(error){panel.replaceChildren(node('p',error.message));}finally{button.disabled=false;}};
  return button;
}
async function showUpdateTargets(offset=0){const box=$('#updates-result');try{const result=await api('updates?offset='+offset+'&limit=10');box.replaceChildren(node('p',result.models+' fuentes de modelos · '+result.applications+' aplicaciones · '+result.untracked_catalog_files+' archivos sin fuente rastreable'));for(const row of result.rows){const detail=document.createElement('details');detail.append(node('summary',(row.label||row.id)+' · '+(row.kind==='model'?row.catalog_file_count+' archivos del catálogo':row.file_found?'ejecutable encontrado':'ejecutable no comprobado')));if(row.kind==='model')detail.append(node('p','Revisiones de enlaces: '+row.catalog_revisions.join(', ')));if(row.kind==='model'){const cached=node('button','Ver documentos guardados');cached.type='button';cached.onclick=()=>showCachedUpdateDocuments(row.id,detail);detail.append(cached);const list=node('button','Ver archivos y comprobar uno');list.type='button';list.onclick=()=>showUpdateFiles(row.id,detail,0);detail.append(list);}if(row.kind==='application'&&['yt-dlp','deno','ffmpeg','ffprobe'].includes(row.id)){if(['yt-dlp','deno'].includes(row.id))detail.append(applicationVersionButton(row.id,detail,true));detail.append(applicationVersionButton(row.id,detail,false),applicationVersionHistoryButton(row.id,detail));if(row.id==='ffmpeg')detail.append(mediaVersionsButton(detail));}if(row.source_url)detail.append(link(row.source_url,'Abrir fuente'));if(row.kind==='model'||row.live_check_supported){const check=node('button','Consultar fuente oficial');check.type='button';check.onclick=async()=>{check.disabled=true;try{const data=await api('updates/check?kind='+encodeURIComponent(row.kind)+'&identifier='+encodeURIComponent(row.id));detail.querySelector('[data-update-check]')?.remove();const panel=node('div','');panel.dataset.updateCheck='true';panel.append(node('p',data.status+' · '+(data.latest_revision||data.tag||'')),node('p',data.note));if(data.missing_file_count)panel.append(node('p',data.missing_file_count+' archivos del catálogo no figuran en la revisión remota; revisar compatibilidad antes de cualquier descarga.'));detail.append(panel);}catch(error){notice(error.message);}finally{check.disabled=false;}};detail.append(check);}else detail.append(node('p','Revisión manual: fuente de versiones pendiente de configurar.'));box.append(detail);}if(offset>0){const prev=node('button','Anterior');prev.onclick=()=>showUpdateTargets(Math.max(0,offset-10));box.append(prev);}if(result.next_offset!==null){const next=node('button','Siguiente');next.onclick=()=>showUpdateTargets(result.next_offset);box.append(next);}box.append(node('p',result.note));}catch(error){box.replaceChildren(node('p',error.message));}}
$('#updates-load').onclick=()=>showUpdateTargets();
