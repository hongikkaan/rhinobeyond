// Read previous preferences only on the same origin. An explicit current value
// (including an empty collection) wins. Persist only deliberate user changes.
const keys = {
  collection: ['rhinobeyond.saved', 'almond.saved'],
  code: ['rhinobeyond-design-code', 'almond-design-code'],
  tab: ['rhinobeyond-structure-tab', 'almond-structure-tab'],
  engine: ['rhinobeyond-structure-engine', 'almond-structure-engine'],
};

export function readPreference(name) {
  const [current, previous] = keys[name];
  try {
    return localStorage.getItem(current) ?? localStorage.getItem(previous);
  } catch {
    return null;
  }
}

export function savePreference(name, value) {
  try {
    localStorage.setItem(keys[name][0], value);
  } catch {
    // Storage may be unavailable in an embedded browser. Keep the UI usable.
  }
}
