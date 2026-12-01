const modelApi = async (path, body) => {
  const response = await fetch('/api/studio/' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store'
  });
  let data = null;
  try { data = response.status === 204 ? null : await response.json(); } catch { /* report status below */ }
  if (!response.ok) throw new Error(data?.detail || data?.error || 'HTTP ' + response.status);
  return data;
};
const modelNode = (tag, value = '') => { const item = document.createElement(tag); item.textContent = value ?? ''; return item; };
const modelNotice = value => { const item = document.querySelector('#notice'); if (item) item.textContent = value || ''; };

document.querySelector('#catalog').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  const box = document.querySelector('#resource-list'); box.replaceChildren();
  try {
    const catalog = await modelApi('resources');
    box.append(modelNode('p', (catalog.notes || []).join(' ')));
    box.append(modelNode('p', 'Inventarios: ' + (catalog.inventories || []).map(x => [x.Nombre, x.Serie, x.Fecha].filter(Boolean).join(' · ')).join(' / ')));
    const labels = {
      temporary_download_recorded: 'Temporal de descarga registrado; revisar en FDM',
      possible_elsewhere_size_match: 'Posible archivo en otra ubicación; revisar identidad',
      recorded_size_match: 'Ruta y tamaño registrados',
      recorded_path_size_unknown: 'Ruta registrada; tamaño del catálogo desconocido',
      recorded_size_mismatch: 'Ruta registrada; tamaño distinto, revisar',
      not_recorded: 'No consta en los inventarios'
    };
    for (const group of catalog.groups || []) {
      const detail = document.createElement('details');
      detail.append(modelNode('summary', group.label + ' · ' + (group.files || []).filter(file => file.status !== 'not_recorded').length + '/' + (group.files || []).length + ' archivos con registro o candidato'));
      for (const file of group.files || []) {
        const row = modelNode('div'); row.className = 'resource';
        row.append(modelNode('strong', file.filename + ' · ' + (labels[file.status] || file.status)));
        row.append(modelNode('p', 'Carpeta del catálogo: ' + file.destination_folder));
        for (const match of file.inventory_path_matches || file.inventory_matches || []) row.append(modelNode('p', 'Inventario ' + match.serial + ' · ' + match.path + ' · ' + match.bytes + ' bytes · ' + (match.captured_at || 'fecha no disponible')));
        for (const match of file.inventory_temporary_matches || []) row.append(modelNode('p', 'Temporal registrado: ' + match.serial + ' · ' + match.path + ' · ' + match.bytes + ' bytes. El tamaño no confirma descarga completa; revisa FDM antes de usarlo.'));
        for (const match of file.inventory_other_locations || []) row.append(modelNode('p', 'Otra ubicación candidata: ' + match.serial + ' · ' + match.path + ' · ' + match.bytes + ' bytes'));
        if (file.other_locations_partial) row.append(modelNode('p', 'Lista parcial de candidatos: ' + file.other_locations_count + ' coincidencias de nombre y tamaño.'));
        if (file.status === 'possible_elsewhere_size_match') row.append(modelNode('p', 'Nombre y tamaño coincidentes no prueban identidad. Comprueba el archivo antes de moverlo o descargarlo de nuevo.'));
        if (file.status === 'recorded_size_mismatch' || file.status === 'recorded_path_size_unknown') row.append(modelNode('p', 'Revisa el archivo registrado antes de descargarlo otra vez.'));
        if (file.status === 'not_recorded' && (catalog.inventories || []).length < 2) row.append(modelNode('p', 'Importa ambos inventarios antes de decidir una descarga.'));
        detail.append(row);
      }
      box.append(detail);
    }
  } catch (error) { box.replaceChildren(modelNode('p', error.message)); }
  finally { button.disabled = false; }
});

document.querySelector('#download-plan').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  const box = document.querySelector('#download-plan-result'); box.replaceChildren();
  try {
    const report = await modelApi('download-plan');
    box.append(modelNode('p', report.note), modelNode('p', (report.planned_files || 0) + ' archivos no registrados. No se inició ninguna descarga.'));
    box.append(modelNode('p', 'Inventarios usados: ' + (report.inventories || []).map(item => item.Nombre + ' · ' + item.Serie + ' · ' + (item.Fecha || 'sin fecha')).join(' / ')));
    if (report.filename_collisions_across_folders?.length) box.append(modelNode('p', 'Nombres repetidos entre carpetas: ' + report.filename_collisions_across_folders.join(', ')));
    for (const folder of report.folders || []) {
      const detail = document.createElement('details'); detail.append(modelNode('summary', folder.destination_folder + ' · ' + folder.files.length + ' archivos'), modelNode('p', 'Guardar en: ' + folder.destination_folder));
      const urls = document.createElement('textarea'); urls.readOnly = true; urls.value = folder.files.map(item => item.url).join('\n'); urls.rows = Math.min(8, folder.files.length + 1); urls.setAttribute('aria-label', 'Enlaces de ' + folder.destination_folder); detail.append(urls);
      for (const item of folder.files) detail.append(modelNode('p', item.filename + ' · ' + (item.size_bytes === null ? 'tamaño no verificado' : item.size_bytes + ' bytes')));
      box.append(detail);
    }
    if (report.without_download_url?.length) box.append(modelNode('p', report.without_download_url.length + ' archivos requieren revisar su URL de descarga.'));
  } catch (error) { box.replaceChildren(modelNode('p', error.message)); }
  finally { button.disabled = false; }
});

async function loadWanProfiles() {
  const data = await modelApi('wan-presets');
  const box = document.querySelector('#wan-profile-list'); box.replaceChildren(modelNode('p', 'Selección actual: ' + (data.current?.preset || 'workflow personalizado')));
  for (const profile of data.presets || []) {
    const detail = document.createElement('details'); detail.append(modelNode('summary', profile.label), modelNode('p', profile.note || ''), modelNode('pre', (profile.required_models || []).join('\n')));
    const button = modelNode('button', 'Seleccionar ' + profile.label); button.type = 'button';
    button.addEventListener('click', async () => {
      button.disabled = true;
      try { await modelApi('adapters/wan', { preset: profile.id }); modelNotice('Perfil seleccionado: ' + profile.label + '. Comprueba sus modelos y nodos antes de ejecutar.'); await loadWanProfiles(); }
      catch (error) { modelNotice(error.message); } finally { button.disabled = false; }
    });
    detail.append(button); box.append(detail);
  }
}
document.querySelector('#wan-profiles').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  try { await loadWanProfiles(); } catch (error) { document.querySelector('#wan-profile-list').replaceChildren(modelNode('p', error.message)); }
  finally { button.disabled = false; }
});

document.querySelector('#adapters').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  const box = document.querySelector('#adapter-list'); box.replaceChildren();
  try {
    const items = await modelApi('adapters');
    const voice = document.querySelector('#voice-check [name=voice]');
    const kokoro = items.find(item => item.family === 'kokoro');
    voice.replaceChildren(new Option('Selecciona una voz', ''), ...(kokoro?.available_voices || []).filter(name => /^e[fm]_/.test(name)).map(name => new Option(name, name)));
    for (const item of items) {
      const detail = document.createElement('details'); detail.append(modelNode('summary', item.family + ' · ' + item.backend + ' · ' + (item.ready ? 'Requisitos locales encontrados' : 'Necesita configuración')));
      detail.append(modelNode('p', (item.problems || []).join(' · ') || 'Inferencia y calidad pendientes de validar.'));
      if (item.suspicious_files?.length) detail.append(modelNode('p', 'Archivos sospechosos: ' + item.suspicious_files.join(', ')));
      if (item.optional_missing_files?.length) detail.append(modelNode('p', 'Recursos opcionales ausentes o rechazados: ' + item.optional_missing_files.join(', ')));
      if (item.model_dir) detail.append(modelNode('p', 'Carpeta seleccionada: ' + item.model_dir));
      const form = document.createElement('form'); form.className = 'form-stack';
      const fields = item.backend === 'native' ? ['model_dir', 'python_executable', 'source_dir', ...(['magihuman', 'framepack'].includes(item.family) ? ['runtime_config'] : [])] : ['workflow_path', 'output_node'];
      for (const name of fields) {
        const label = modelNode('label', name); const input = document.createElement('input'); input.name = name;
        input.value = item.configuration?.[name] || (name === 'model_dir' ? item.model_dir : name === 'python_executable' ? item.python_executable : '') || '';
        label.append(input); form.append(label);
      }
      const save = modelNode('button', 'Guardar adaptador'); save.type = 'submit'; form.append(save);
      form.addEventListener('submit', async submit => {
        submit.preventDefault(); save.disabled = true;
        try {
          const config = {}; for (const name of fields) config[name] = form.elements.namedItem(name).value;
          await modelApi('adapters/' + encodeURIComponent(item.family), config);
          modelNotice('Adaptador ' + item.family + ' guardado. Vuelve a detectar para comprobarlo.');
        } catch (error) { modelNotice(error.message); } finally { save.disabled = false; }
      });
      detail.append(form); box.append(detail);
    }
    modelNotice('Diagnóstico terminado. No se han descargado pesos.');
  } catch (error) { box.replaceChildren(modelNode('p', error.message)); modelNotice(error.message); }
  finally { button.disabled = false; }
});

let validationId = null;
async function showValidation() {
  if (!validationId) return;
  const report = await modelApi('validations/' + encodeURIComponent(validationId));
  const box = document.querySelector('#validation-result'); box.replaceChildren(modelNode('h3', report.id + ' · ' + report.status), modelNode('p', report.message || ''));
  const audio = document.querySelector('#validation-audio'); audio.hidden = !report.audio_url;
  if (report.audio_url && audio.getAttribute('src') !== report.audio_url) audio.src = report.audio_url;
  if (!report.audio_url) { audio.pause(); audio.removeAttribute('src'); }
  box.append(modelNode('pre', JSON.stringify({ audio: report.audio, transcription: report.transcription, models: report.models, human_review: report.human_review, elapsed_seconds: report.elapsed_seconds }, null, 2)));
  if (!report.active && report.audio?.decoded) {
    for (const [label, accepted] of [['Aprobar voz después de escuchar', true], ['Rechazar voz', false]]) {
      const button = modelNode('button', label); button.type = 'button';
      button.addEventListener('click', async () => {
        button.disabled = true;
        try { await modelApi('validations/' + encodeURIComponent(validationId) + '/review', { accepted, comment: '' }); await showValidation(); }
        catch (error) { modelNotice(error.message); } finally { button.disabled = false; }
      });
      box.append(button);
    }
  }
}
document.querySelector('#voice-check').addEventListener('submit', async event => {
  event.preventDefault(); const form = event.currentTarget; const submit = form.querySelector('[type=submit]'); submit.disabled = true;
  try {
    const values = new FormData(form);
    const created = await modelApi('validations', { text: values.get('text'), voice: values.get('voice'), device: values.get('device'), transcribe: form.elements.namedItem('transcribe').checked });
    validationId = created.id; await showValidation();
  } catch (error) { modelNotice(error.message); }
  finally { submit.disabled = false; }
});
document.querySelector('#check-history').addEventListener('click', async () => {
  const box = document.querySelector('#validation-result'); box.replaceChildren();
  try {
    const results = await modelApi('validations');
    for (const report of results) { const button = modelNode('button', report.created_at + ' · ' + report.status + ' · ' + report.request.voice); button.type = 'button'; button.addEventListener('click', () => { validationId = report.id; showValidation().catch(error => modelNotice(error.message)); }); box.append(button); }
    if (!results.length) box.append(modelNode('p', 'Todavía no hay pruebas ejecutadas en este equipo.'));
  } catch (error) { modelNotice(error.message); }
});
