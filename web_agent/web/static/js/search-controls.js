// Presentation of the existing per-session auto/on/off preference; no API policy here.
export function createSearchControls({group, toggle, label, close, disabled}, t, onChange) {
  let mode = 'auto', busy = false;
  function sync(value = 'auto', locked = false) {
    mode = ['auto', 'on', 'off'].includes(value) ? value : 'auto';
    busy = locked;
    const manual = mode === 'on';
    group.classList.toggle('is-manual', manual);
    label.hidden = !manual;
    close.hidden = !manual;
    const key = mode === 'off' ? 'search.disabledHint' : manual ? 'search.returnAuto' : 'search.enableManual';
    toggle.dataset.i18nAria = key; toggle.dataset.i18nTitle = key;
    toggle.setAttribute('aria-label', t(key)); toggle.title = t(key);
    toggle.setAttribute('aria-pressed', String(manual));
    toggle.disabled = busy || mode === 'off';
    close.disabled = busy;
    disabled.checked = mode === 'off';
    disabled.disabled = busy;
  }
  function change(next, focusTarget = toggle) {
    if (busy) return;
    const focus = () => { if (!focusTarget.disabled && !focusTarget.hidden) focusTarget.focus(); };
    Promise.resolve(onChange(next)).then(focus, focus);
  }
  toggle.addEventListener('click', () => {
    if (mode !== 'off') change(mode === 'on' ? 'auto' : 'on');
  });
  close.addEventListener('click', () => { if (mode === 'on') change('auto'); });
  disabled.addEventListener('change', () => change(disabled.checked ? 'off' : 'auto', disabled));
  sync();
  return {sync};
}
