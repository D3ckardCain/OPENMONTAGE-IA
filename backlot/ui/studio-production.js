const productionQuery = new URLSearchParams(location.search);
let productionProjectId = productionQuery.get('project') || null;
let projectSnapshot = null;
const productionApi = async (path, method = 'GET', body) => {
  const response = await fetch('/api/studio/' + path, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store'
  });
  let data = null;
  try { data = response.status === 204 ? null : await response.json(); } catch { /* report status below */ }
  if (!response.ok) throw new Error(data?.detail || data?.error || 'HTTP ' + response.status);
  return data;
};
const productionText = (selector, value) => { const element = document.querySelector(selector); if (element) element.textContent = value ?? ''; };
const productionNode = (tag, text = '') => { const element = document.createElement(tag); element.textContent = text; return element; };

function renderProjectReview(snapshot) {
  projectSnapshot = snapshot;
  productionText('#title', snapshot?.request?.title || snapshot?.title || productionProjectId || '');
  productionText('#production-heading', snapshot?.request?.title || 'Revisión del proyecto');
  productionText('#status', snapshot?.job?.status || 'Sin estado');
  productionText('#message', snapshot?.job?.message || '');
  const verification = document.querySelector('#render-verification');
  verification.replaceChildren();
  if (snapshot?.render_verification) {
    const report = snapshot.render_verification;
    verification.append(productionNode('h3', 'Verificación técnica: ' + report.status + (snapshot.verification_current ? ' · vigente' : ' · revisar datos o revisión')));
    if (report.error) verification.append(productionNode('p', report.error));
    for (const reason of snapshot.verification_reasons || []) verification.append(productionNode('p', reason));
    for (const output of report.outputs || []) {
      const duration = Number(output.duration_seconds);
      verification.append(productionNode('p', output.width + '×' + output.height + ' · ' + (Number.isFinite(duration) ? duration.toFixed(2) : 'duración no disponible') + ' s · ' + (output.audio_streams ?? 'sin dato') + ' pistas de audio · decodificación completa: ' + (output.full_decode_passed ? 'correcta' : 'sin confirmar')));
    }
    verification.append(productionNode('p', 'Esta revisión no acredita calidad visual, originalidad ni exactitud del contenido.'));
  }
  const artifacts = document.querySelector('#artifacts'); artifacts.replaceChildren();
  for (const artifact of snapshot?.artifacts || []) {
    const link = productionNode('a', artifact.name); link.href = artifact.url; artifacts.append(link);
  }
  const outputs = document.querySelector('#outputs'); outputs.replaceChildren();
  for (const output of snapshot?.outputs || []) {
    const row = productionNode('div'); const link = productionNode('a', output.name); link.href = output.url; row.append(link);
    if (/\.(mp4|webm)$/i.test(output.name || '')) { const video = document.createElement('video'); video.controls = true; video.src = output.url; row.append(video); }
    outputs.append(row);
  }
  document.querySelector('#creation').hidden = true;
  document.querySelector('#production').hidden = false;
}

async function loadProjectReview() {
  if (!productionProjectId) return;
  try { renderProjectReview(await productionApi('projects/' + encodeURIComponent(productionProjectId))); }
  catch (error) { productionText('#status', 'No se pudo consultar el proyecto'); productionText('#message', error.message); }
}

async function loadProductionBootstrap() {
  try {
    const data = await productionApi('bootstrap');
    const field = document.querySelector('#create [name="pipeline"]');
    if (field && !field.options.length) field.replaceChildren(...(data.pipelines || []).map(item => new Option(item.name + ' · ' + item.stages.length + ' etapas', item.name)));
    const query = productionQuery;
    document.querySelector('#create [name="title"]').value = (query.get('title') || '').slice(0, 150);
    document.querySelector('#create [name="brief"]').value = (query.get('brief') || '').slice(0, 12000);
    document.querySelector('#create [name="reference"]').value = (query.get('reference') || '').slice(0, 2000);
  } catch (error) { productionText('#production-message', error.message); }
}

document.querySelector('#create').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = new FormData(form);
  const performance = String(values.get('performance_import_id') || '').trim();
  const body = {
    title: String(values.get('title') || '').trim(), brief: String(values.get('brief') || ''),
    pipeline: String(values.get('pipeline') || ''), language: String(values.get('production_language') || 'es'),
    reference: String(values.get('reference') || ''), automatic: form.elements.namedItem('automatic').checked
  };
  if (performance) body.performance_import_id = performance;
  const submit = form.querySelector('[type="submit"]'); submit.disabled = true;
  try {
    const created = await productionApi('projects', 'POST', body);
    if (!created?.project_id) throw new Error('Falta el identificador del proyecto. Revisa Proyectos antes de repetir la creación.');
    productionProjectId = created.project_id;
    const query = new URLSearchParams(location.search); query.set('project', productionProjectId);
    history.replaceState(null, '', location.pathname + '?' + query.toString() + '#production');
    await loadProjectReview();
    productionText('#delivery-retry-result', '');
  } catch (error) { productionText('#production-message', error.message); }
  finally { submit.disabled = false; }
});

document.querySelector('#production-start').addEventListener('click', async event => {
  const button = event.currentTarget; if (!productionProjectId) return;
  button.disabled = true;
  try { await productionApi('projects/' + encodeURIComponent(productionProjectId) + '/start', 'POST', {}); await loadProjectReview(); }
  catch (error) { productionText('#message', error.message); }
  finally { button.disabled = false; }
});

document.querySelector('#retry-final-delivery').addEventListener('click', async event => {
  const button = event.currentTarget; if (!productionProjectId) return;
  button.disabled = true;
  try {
    await productionApi('final-delivery/' + encodeURIComponent(productionProjectId) + '/retry', 'POST', {});
    productionText('#delivery-retry-result', 'Entrega final recuperada sin volver a generar.');
    await loadProjectReview();
  } catch (error) { productionText('#delivery-retry-result', error.message); }
  finally { button.disabled = false; }
});

async function loadReferenceReport() {
  if (!productionProjectId) return;
  const box = document.querySelector('#reference-result'); box.replaceChildren();
  try {
    const report = await productionApi('reference-video/' + encodeURIComponent(productionProjectId));
    box.append(productionNode('h3', 'Análisis: ' + (report.status || 'sin datos')));
    box.append(productionNode('p', 'Verificación de hechos externos: pendiente'));
    for (const gap of report.gaps || []) box.append(productionNode('p', gap));
    if (report.frames?.length) for (const frame of report.frames) box.append(productionNode('p', frame.note || frame.timestamp || 'Fotograma analizado'));
  } catch (error) { box.append(productionNode('p', error.message)); }
}

async function loadReferenceContext() {
  if (!productionProjectId) return;
  try {
    const project = await productionApi('projects/' + encodeURIComponent(productionProjectId));
    const title = project?.request?.title || project?.title || productionProjectId;
    productionText('#title', title);
    const input = document.querySelector('#reference-url');
    if (input.dataset.project !== productionProjectId) { input.value = project.reference_video_url || ''; input.dataset.project = productionProjectId; }
  } catch (error) { productionText('#reference-result', error.message); }
}

document.querySelector('#reference-download').addEventListener('click', async event => {
  const button = event.currentTarget; if (!productionProjectId) { productionText('#reference-result', 'Selecciona primero un proyecto.'); return; }
  const url = document.querySelector('#reference-url').value.trim();
  if (!url) { productionText('#reference-result', 'Indica el enlace del video de YouTube'); return; }
  button.disabled = true;
  try {
    await productionApi('reference-video/' + encodeURIComponent(productionProjectId) + '/analyze', 'POST', {
      url, vision: document.querySelector('#reference-vision').checked,
      transcribe: document.querySelector('#reference-transcribe').checked,
      summary: document.querySelector('#reference-summary').checked,
      vision_model: document.querySelector('#reference-vision-model').value
    });
    await loadReferenceReport();
  } catch (error) { productionText('#reference-result', error.message); }
  finally { button.disabled = false; }
});
document.querySelector('#reference-report').addEventListener('click', loadReferenceReport);

window.addEventListener('studio-module-change', event => {
  if (event.detail === 'production') {
    if (productionProjectId) loadProjectReview(); else loadProductionBootstrap();
  }
  if (event.detail === 'references' && productionProjectId) loadReferenceContext();
});
if (location.hash === '#production') { if (productionProjectId) loadProjectReview(); else loadProductionBootstrap(); }
if (location.hash === '#references' && productionProjectId) loadReferenceContext();
