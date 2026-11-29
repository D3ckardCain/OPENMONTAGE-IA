const workspaces = new Set(['video', 'audio', 'subtitles', 'library', 'edit-projects']);
let editorModule;
let currentWorkspace = workspaces.has(location.hash.slice(1)) ? location.hash.slice(1) : 'video';

function markWorkspace(name) {
  currentWorkspace = name;
  for (const button of document.querySelectorAll('[data-editor-workspace]')) {
    const selected = button.dataset.editorWorkspace === name;
    if (selected) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
}

async function openAdvancedEditor(name = currentWorkspace) {
  if (!workspaces.has(name)) name = 'video';
  markWorkspace(name);
  editorModule ||= import('./editor.js');
  await editorModule;
  window.dispatchEvent(new CustomEvent('studio-workspace', { detail: name }));
}

window.addEventListener('studio-module-change', event => {
  if (event.detail === 'editor-advanced') openAdvancedEditor(currentWorkspace);
});

document.querySelectorAll('[data-editor-workspace]').forEach(button => {
  button.addEventListener('click', () => openAdvancedEditor(button.dataset.editorWorkspace));
});
