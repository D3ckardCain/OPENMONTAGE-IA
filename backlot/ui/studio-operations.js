const $ = selector => document.querySelector(selector);
const make = (tag, text = '') => { const element = document.createElement(tag); element.textContent = text; return element; };
const actionButton = (label, handler) => { const button = make('button', label); button.type = 'button'; button.className = 'quiet-button'; button.addEventListener('click', handler); return button; };

async function api(path, method = 'GET', body) {
  const response = await fetch('/api/studio/' + path, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store'
  });
  let data = null;
  try { data = response.status === 204 ? null : await response.json(); } catch { /* surface the HTTP status below */ }
  if (!response.ok) throw new Error(data?.detail || data?.error || 'HTTP ' + response.status);
  return data;
}

function announce(selector, message, error = false) {
  const target = $(selector);
  if (!target) return;
  target.textContent = message;
  target.dataset.state = error ? 'error' : 'ready';
}

async function loadQueue() {
  const box = $('#queue-result');
  const expanded = new Set([...box.querySelectorAll('details[open]')].map(item => item.dataset.id));
  const report = await api('queue');
  box.replaceChildren(make('p', 'Estado: ' + (report.status || 'desconocido') + (report.message ? ' · ' + report.message : '')));
  for (const item of report.items || []) {
    const detail = document.createElement('details');
    detail.dataset.id = item.id;
    detail.open = expanded.has(item.id);
    detail.append(make('summary', (item.title || item.project_id) + ' · ' + item.status));
    if (item.projects_root) detail.append(make('p', item.projects_root));
    if (item.message) detail.append(make('p', item.message));
    const progress = item.progress;
    if (progress) {
      detail.append(make('p', progress.available ? 'Productor: ' + progress.status + ' · ' + (progress.message || '') : (progress.message || 'Progreso no disponible')));
      if (progress.updated_at) detail.append(make('p', 'Última actividad guardada: ' + progress.updated_at));
      if (progress.total_stages) {
        detail.append(make('p', progress.completed_stages + ' / ' + progress.total_stages + ' etapas completadas'));
        for (const stage of progress.stages || []) detail.append(make('p', stage.name + ' · ' + stage.status));
      }
    }
    const open = actionButton('Abrir proyecto', () => { location.href = '/studio?project=' + encodeURIComponent(item.project_id) + '#video'; });
    open.disabled = item.projects_root !== report.projects_root || progress?.available === false;
    detail.append(open);
    if (['blocked', 'stopped', 'interrupted', 'awaiting_input', 'awaiting_human'].includes(item.status)) {
      const retry = actionButton('Volver a poner pendiente', async () => { try { await api('queue/retry', 'POST', { id: item.id }); await loadQueue(); } catch (error) { announce('#queue-inspection', error.message, true); } });
      retry.disabled = Boolean(report.worker_active); detail.append(retry);
    }
    const remove = actionButton('Retirar de la cola', async () => { try { await api('queue/remove', 'POST', { id: item.id }); await loadQueue(); announce('#queue-inspection', 'Registro retirado; archivos del proyecto conservados.'); } catch (error) { announce('#queue-inspection', error.message, true); } });
    remove.disabled = Boolean(report.worker_active); detail.append(remove);
    if (item.status === 'pending') for (const [direction, label] of [['up', 'Subir'], ['down', 'Bajar']]) {
      const move = actionButton(label, async () => { try { await api('queue/move', 'POST', { id: item.id, direction }); await loadQueue(); } catch (error) { announce('#queue-inspection', error.message, true); } });
      move.disabled = Boolean(report.worker_active) || report.items.indexOf(item) === (direction === 'up' ? 0 : report.items.length - 1); detail.append(move);
    }
    box.append(detail);
  }
  if (!(report.items || []).length) box.append(make('p', 'No hay proyectos en la cola.'));
  $('#queue-start').disabled = Boolean(report.worker_active);
}

$('#queue-load').addEventListener('click', () => loadQueue().catch(error => announce('#queue-inspection', error.message, true)));
$('#queue-add').addEventListener('click', async () => {
  const projectId = $('#project-select').value;
  if (!projectId) return announce('#queue-inspection', 'Selecciona primero un proyecto existente.', true);
  try { await api('queue/enqueue', 'POST', { project_id: projectId }); await loadQueue(); announce('#queue-inspection', 'Proyecto añadido. Añadirlo no inicia generación.'); }
  catch (error) { announce('#queue-inspection', error.message, true); }
});
$('#queue-inspect').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  try {
    const report = await api('queue/inspect'), box = $('#queue-inspection'); box.replaceChildren();
    box.append(make('h3', report.ready ? 'Cola preparada según estas comprobaciones' : 'Revisa la cola antes de ejecutar'), make('p', report.note || ''));
    box.append(make('p', 'Ollama: ' + (report.model_status?.configured || 'sin modelo seleccionado') + ' · ' + (report.model_status?.installed ? 'instalado' : report.model_status?.checked ? 'no figura en Ollama' : 'sin comprobar')));
    for (const problem of report.storage?.problems || []) box.append(make('p', problem));
    for (const problem of report.problems || []) box.append(make('p', problem));
    if (!(report.items || []).length) box.append(make('p', 'No hay proyectos en la cola.'));
    for (const item of report.items || []) box.append(make('p', (item.title || item.project_id) + ' · ' + ((item.problems || []).join('; ') || item.status)));
  } catch (error) { announce('#queue-inspection', error.message, true); }
  finally { button.disabled = false; }
});
for (const action of ['start', 'pause']) $('#queue-' + action).addEventListener('click', async () => {
  try { await api('queue/' + action, 'POST', {}); await loadQueue(); }
  catch (error) { announce('#queue-inspection', error.message, true); }
});

$('#finals-load').addEventListener('click', async event => {
  const button = event.currentTarget, box = $('#finals-result'); button.disabled = true;
  try {
    const report = await api('finals'); box.replaceChildren(make('p', report.note || 'Disponibilidad sin verificar integridad'));
    if (report.truncated) box.append(make('p', 'Lista parcial: se alcanzó el límite de proyectos.'));
    if (report.root_available === false) box.append(make('p', 'El disco de proyectos no está disponible. Conéctalo para consultar los finales.'));
    else if (!(report.projects || []).length) box.append(make('p', 'No hay entregas o verificaciones registradas en este disco.'));
    const labels = { passed: 'Verificado técnicamente', failed: 'Verificación fallida', running: 'Verificación en curso', unknown: 'Sin verificación' };
    for (const project of report.projects || []) {
      const detail = document.createElement('details');
      detail.append(make('summary', project.title + ' · ' + (labels[project.verification_status] || project.verification_status) + (project.verification_current ? ' · vigente' : ' · revisar datos o revisión')));
      detail.append(make('p', project.copied ? (project.final_copy_current ? 'Copia final registrada y vigente' : 'Copia registrada; revisar datos o revisión') : 'Render en el proyecto'));
      for (const output of project.outputs || []) detail.append(make('p', (output.available ? 'Disponible: ' : 'No disponible: ') + output.path));
      box.append(detail);
    }
    for (const error of report.errors || []) box.append(make('p', error.project_id + ': ' + error.message));
  } catch (error) { announce('#finals-result', error.message, true); }
  finally { button.disabled = false; }
});

$('#setup-report').addEventListener('click', async () => {
  try { const report = await api('setup'); const box = $('#setup-report-result'); box.replaceChildren(make('p', report.note || 'Preparación consultada.')); for (const issue of report.problems || []) box.append(make('p', issue)); }
  catch (error) { announce('#setup-report-result', error.message, true); }
});
$('#setup-save-report').addEventListener('click', async () => {
  try { const report = await api('setup/report', 'POST', {}); announce('#setup-report-result', report.note || 'Informe local guardado.'); }
  catch (error) { announce('#setup-report-result', error.message, true); }
});
$('#setup-discover').addEventListener('click', async event => {
  const button = event.currentTarget; button.disabled = true;
  try {
    const roots = $('#setup-roots').value.trim().split(/\r?\n/).map(value => value.trim()).filter(Boolean);
    const report = await api('setup/discover', 'POST', roots.length ? { roots } : {}), box = $('#setup-discovery-result'); box.replaceChildren();
    box.append(make('p', report.entries_examined + ' entradas revisadas · ' + (report.limited ? 'Búsqueda limitada; puedes acotar las carpetas' : 'Búsqueda terminada')));
    for (const root of report.roots || []) box.append(make('p', root.path + ' · ' + (root.available ? 'conectado' : 'no disponible')));
    for (const app of report.applications || []) {
      if (!app.candidates?.length) continue;
      const detail = document.createElement('details'); detail.append(make('summary', app.label + ' · ' + app.candidates.length + ' candidatos'));
      if (app.configured_executable) detail.append(make('p', 'Ruta conservada: ' + app.configured_executable));
      for (const path of app.candidates) {
        detail.append(make('p', path));
        detail.append(actionButton('Vincular esta ruta de ' + app.label, async buttonEvent => {
          const control = buttonEvent.currentTarget; control.disabled = true;
          try { await api('applications/' + encodeURIComponent(app.id), 'POST', { executable: path }); announce('#setup-report-result', 'Ruta de ' + app.label + ' guardada. El ejecutable no se inició.'); }
          catch (error) { announce('#setup-report-result', error.message, true); control.disabled = false; }
        }));
      }
      box.append(detail);
    }
    if (report.python_candidates?.length) { const detail = document.createElement('details'); detail.append(make('summary', 'Intérpretes Python encontrados')); for (const path of report.python_candidates) detail.append(make('p', path)); box.append(detail); }
    if (report.installers_not_executed?.length) { const detail = document.createElement('details'); detail.append(make('summary', 'Posibles instaladores, sin ejecutar')); for (const path of report.installers_not_executed) detail.append(make('p', path)); box.append(detail); }
    for (const error of report.errors || []) box.append(make('p', error)); box.append(make('p', report.note || 'No se ejecutó ningún candidato.'));
  } catch (error) { announce('#setup-discovery-result', error.message, true); }
  finally { button.disabled = false; }
});

$('#setup-runtime-family').addEventListener('change', () => { $('#setup-runtime-form').hidden = true; delete $('#setup-runtime-form').dataset.family; });
$('#setup-runtime-load').addEventListener('click', async () => {
  const family = $('#setup-runtime-family').value;
  try {
    const report = await api('setup/runtime/' + family); if (family !== $('#setup-runtime-family').value) return;
    const form = $('#setup-runtime-form'), fields = $('#setup-runtime-fields'); fields.replaceChildren();
    for (const [name, labelText] of Object.entries(report.fields || {})) {
      const label = make('label', labelText), input = document.createElement('input'); input.name = name; input.value = report.values?.[name] || ''; input.placeholder = 'Ruta local absoluta'; input.required = true; label.append(input); fields.append(label);
    }
    form.dataset.family = family; form.hidden = false;
  } catch (error) { announce('#setup-report-result', error.message, true); }
});
$('#setup-runtime-form').addEventListener('submit', async event => {
  event.preventDefault(); const form = event.currentTarget, family = form.dataset.family; if (!family) return;
  const values = Object.fromEntries(new FormData(form));
  try { await api('setup/runtime/' + family, 'POST', values); announce('#setup-report-result', 'Configuración de ' + family + ' guardada. No se movieron pesos ni se inició generación.'); }
  catch (error) { announce('#setup-report-result', error.message, true); }
});
