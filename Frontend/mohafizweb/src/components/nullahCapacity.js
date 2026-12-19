// Hover text for a nullah. Capacities are from the JICA flood study of the
// Lai Nullah basin (openjicareport.jica.go.jp/pdf/11734035_11.pdf): Table
// R B.6 (the three kas) and R B.7 (Lai Nullah). `flows` comes from the
// backend for the storm currently being simulated.
const CAPACITY = {
  'Bedarawali Kas': '730 m³/s (JICA survey, lower 2.2 km)',
  'Tenawali Kas': '320 m³/s (JICA survey, lower 2.2 km)',
  'Saidpur Kas': '200 m³/s (JICA survey, lower 3.5 km)',
  'Saidpur + Tenawali Kas': '520 m³/s (sum of the two surveys)',
};

// The backend passes one number around: a storm in mm (plus a blockage code),
// or, from 10,000,000 up, a river overflow in centimetres above the banks.
export const levelText = (wl) => (wl >= 1e7
  ? `${((wl % 100000) / 100).toFixed(2)} m over banks`
  : `${Math.round((wl % 1000) * 10) / 10} mm storm`);
export const buildingStormLimit = (wl) => (wl >= 1e7 ? 0 : wl % 1000);

// Table R B.7, Lai Nullah between bridges, upstream to downstream (m3/s).
const LAI_SECTIONS = [
  ['Kattarian – Parrian', 640], ['Parrian – Khayaban', 690], ['Khayaban – Pir Wadhai', 880],
  ['Pir Wadhai – Gunj Mandi', 890], ['Gunj Mandi – Ratta', 890], ['Ratta – City Saddar', 880],
  ['City Saddar – Gawal Mandi', 850], ['Gawal Mandi – Murree Rd', 800], ['Murree Rd – Railway Rd', 780],
  ['Railway Rd – Dhok C. Din', 770], ['Dhok C. Din – Chaklala', 620],
];
const laiTable = `<table style="font-size:11px;margin-top:4px;border-collapse:collapse">${LAI_SECTIONS
  .map(([n, c]) => `<tr><td style="padding-right:10px">${n}</td><td><b>${c}</b></td></tr>`)
  .join('')}</table>`;

// The app's text colour is light, and MapLibre popups are white.
const dark = (html) => `<div style="color:#0f172a">${html}</div>`;

export function nullahPopupHTML(props, flows) {
  const name = props.nullah;
  const small = 'color:#64748b;font-size:11px;max-width:230px';
  if (!name) {
    return dark(`<strong>${props.name || 'Unnamed stream'}</strong><br/>Capacity: <b>not measured</b>
      <div style="${small}">No surveyed figure. JICA found these streams' banks generally adequate, so they flood only when Lai Nullah backs up into them.</div>`);
  }
  let now = `<div style="${small}">Run a simulation to see the flow in this nullah.</div>`;
  const f = flows && flows[name];
  if (f && f.over_banks_m !== undefined) {
    now = `<div style="margin-top:4px;color:#dc2626">Water now <b>${f.over_banks_m} m above the banks</b></div>`;
  } else if (f) {
    const full = Math.round((100 * f.flow) / f.capacity);
    const over = f.flow > f.capacity;
    now = `<div style="margin-top:4px;color:${over ? '#dc2626' : '#15803d'}">
      Flow now: <b>${f.flow} m³/s</b> (${full}% of ${f.capacity}${name === 'Lai Nullah' ? ', the tightest section' : ''})<br/>
      <b>${over ? 'OVERFLOWING' : 'Inside its banks'}</b>${f.blocked_percent
        ? `<br/>Capacity cut by ${f.blocked_percent}% (blocked)` : ''}</div>`;
  }
  const capacity = !CAPACITY[name] && name !== 'Lai Nullah'
    ? 'Capacity: <b>not measured</b> (model estimate)'
    : name === 'Lai Nullah'
    ? `Capacity by section, m³/s (JICA, design after improvement)${laiTable}`
    : `Capacity: <b>${CAPACITY[name]}</b>`;
  return dark(`<strong>${name}</strong><br/>${capacity}${now}`);
}
