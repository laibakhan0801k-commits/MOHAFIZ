// AI suggestions beyond the map tools. The backend runs each one that changes
// water through the flood model, with the assumed size shown under it.
export default function OtherIdeas({ ideas, T, onAdd, added }) {
  if (!ideas || ideas.length === 0) return null;
  return (
    <div style={{ marginTop: 10, padding: 10, borderRadius: 11, border: '1px dashed ' + T.line, background: T.ink }}>
      <div style={{ fontSize: 11.5, fontWeight: 800, color: T.paper }}>💡 Other ideas from AI</div>
      <div style={{ fontSize: 9.5, color: T.mint, opacity: 0.75, marginBottom: 6 }}>
        Each idea is tested on its own in the flood model. Sizes are assumed, so results are estimates.
      </div>
      {ideas.map(function (idea, i) {
        var r = idea.impact;
        var places = idea.places || [];
        var keys = places.map(function (p, j) { return 'idea_' + i + '_' + j + '_' + p.location.lon.toFixed(6); });
        var done = keys.length > 0 && keys.every(function (k) { return added && added[k]; });
        return (
          <div key={i} style={{ marginTop: 8, fontSize: 10.5, color: T.mint, lineHeight: 1.4 }}>
            <b style={{ color: T.paper }}>{idea.title}</b>
            {idea.where ? ' · ' + idea.where : ''}
            <div style={{ opacity: 0.85 }}>{idea.how_it_helps}</div>
            {r && (
              <div style={{ color: T.flow, fontWeight: 700 }}>
                Area saved {r.area_saved_m2.toLocaleString()} m² ({r.flooded_m2 ? (100 * r.area_saved_m2 / r.flooded_m2).toFixed(1) : '0.0'}% of flooded area) · buildings {r.buildings_before} → {r.buildings_after} · roads {r.roads_before} → {r.roads_after}
              </div>
            )}
            <div style={{ fontSize: 9.5, opacity: 0.65 }}>{r ? 'Assumed: ' + idea.note : idea.note}</div>
            {onAdd && places.length > 0 && (
              <button
                disabled={done}
                onClick={function () {
                  places.forEach(function (p, j) { if (!added[keys[j]]) onAdd(p, keys[j]); });
                }}
                style={{
                  marginTop: 4, width: '100%', padding: '6px', borderRadius: 8, border: 'none',
                  background: done ? T.line : T.flow, color: done ? T.mint : T.ink,
                  fontSize: 10.5, fontWeight: 700, cursor: done ? 'default' : 'pointer',
                }}
              >
                {done ? '✓ Added to plan' : 'Add to plan'}
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
