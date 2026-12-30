const PY = 'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/', V = new URL(location.href).searchParams.get('v') || '';
importScripts(PY + 'pyodide.js');
const CODE = ['engine.py', 'tags.py', 'manual.py', 'zh_glossary.py', 'army.py', 'altlist.py'];
const DATA = ['Last_update', 'Factions', 'Datasheets', 'Datasheets_models', 'Datasheets_wargear', 'Datasheets_abilities', 'Datasheets_keywords', 'Datasheets_unit_composition', 'Datasheets_models_cost', 'Datasheets_options', 'Abilities', 'Detachments', 'Detachment_abilities', 'Stratagems', 'Enhancements'].map(f => f + '.csv').concat(['zh_units.json', 'zh_wargear.json', 'zh_dets.json', 'zh_scout.json', 'zh_sum.json', 'zh_comm.json', 'unit_alias.json']);
const say = s => postMessage({ t: 'say', s });
let py, call;
async function get(u) { const r = await fetch(u + '?v=' + V); if (!r.ok) throw new Error('下載不到 ' + u); return new Uint8Array(await r.arrayBuffer()); }
async function boot() {
  say('正在下載模擬引擎（第一次比較久）…');
  const zip = get('engine.zip'), files = Promise.all(CODE.concat(DATA.map(f => 'data/' + f)).map(async f => ['/m/' + f, await get('../' + f)]));
  const rules = get('../rules/index.json').then(b => Promise.all(JSON.parse(new TextDecoder().decode(b)).map(async f => ['/m/rules/' + f, await get('../rules/' + f)])));
  const idx = get('../metalists/data/index.json');
  py = await loadPyodide({ indexURL: PY });
  py.unpackArchive((await zip).buffer, 'zip', { extractDir: '/' });
  for (const d of ['/m/data', '/m/rules', '/m/metalists/data', '/s/sim/cache', '/s/web/maps']) py.FS.mkdirTree(d);
  for (const [p, b] of (await files).concat(await rules)) py.FS.writeFile(p, b);
  py.FS.writeFile('/m/metalists/data/index.json', await idx);
  await mapData('p13');
  say('正在啟動模擬引擎…');
  py.runPython(`
import os, sys, json, random, time, traceback
sys.path[:0] = ['/s/sim', '/m']
import web_server as W
import board as BD
W.api_report = None
def _preset(st, q):
    import meta, deploy
    from game import Game
    from ai import SimpleAI
    from shapes import outline
    m = (*q['match'], BD.cur_map())
    if m not in W.PRESET:
        random.seed(1)
        g = Game(*meta.pair(*m[:2]), SimpleAI(), SimpleAI(), seed=1, first='red')
        deploy.run(g)
        W.PRESET[m] = dict(ok=True, emb={u['id']: dict(t=u['in']) for u in g.units if u.get('in')},
            units={u['id']: [dict(pos=[round(v, 3) for v in x['pos']], outline=[[round(a, 3), round(b, 3)] for a, b in outline(x['shape'], *x['pos'], 12)]) for x in u['models']] for u in g.units if not u['reserve']})
    return W.PRESET[m]
W.API['/api/preset'] = _preset
W.API.pop('/api/report', None)
def _call(path, body):
    t0 = time.time()
    try:
        body = json.loads(body)
        fn = W.API[path]
        BD.use_map((body.get('state') or {}).get('map') or body.get('map'))
        if path in W.NOLOCK:
            return json.dumps(fn(body.get('state') or {}, body), ensure_ascii=False)
        try:
            W.human_guard(set(body.get('human') or []))
            if body.get('dice_mode') and body.get('seed') is not None:
                W._DICE = (int(body['seed']), body.get('dice') or [], set(body.get('human') or []))
                random.seed(int(body['seed']))
            out = fn(body.get('state') or {}, body)
        except W.DO.NeedDice as nd:
            out = dict(need=nd.info)
        finally:
            W.human_guard(set())
            W._DICE = None
        out['secs'] = round(time.time() - t0, 2)
        return json.dumps(out, ensure_ascii=False)
    except Exception as e:
        traceback.print_exc()
        return json.dumps(dict(error=f'{type(e).__name__}: {e}'), ensure_ascii=False)
`);
  call = py.globals.get('_call');
  postMessage({ t: 'ready' });
}
const maps = new Set();
async function mapData(id) {
  if (!/^p\d+$/.test(id) || maps.has(id)) return;
  const [j, z] = await Promise.all([get('maps/' + id + '.json'), get('maps/' + id + '.zip')]);
  py.FS.writeFile('/s/web/maps/' + id + '.json', j); py.FS.utime('/s/web/maps/' + id + '.json', 1000, 1000);
  py.FS.mkdirTree('/s/sim/cache/' + id); py.unpackArchive(z.buffer, 'zip', { extractDir: '/s/sim/cache/' + id }); maps.add(id);
}
const have = new Set();
async function faction(slug) { if (!/^[a-z-]+$/.test(slug) || have.has(slug) || ['my', 'index'].includes(slug)) return; py.FS.writeFile('/m/metalists/data/' + slug + '.json', await get('../metalists/data/' + slug + '.json')); have.add(slug); }
let chain = boot().then(() => true, e => { postMessage({ t: 'dead', s: String(e.message || e).trim().split('\n').pop() }); return false; });
onmessage = e => {
  const { id, path, body } = e.data;
  chain = chain.then(async ok => {
    if (!ok) { postMessage({ id, out: JSON.stringify({ error: '模擬引擎沒開起來，請重新整理' }) }); return false; }
    try {
      const b = JSON.parse(body), mid = (b.state || {}).map || b.map; if (mid) await mapData(mid); if (b.slug) await faction(b.slug);
      for (const k of (b.match || (b.state || {}).match || [])) if (k.includes(':')) await faction(k.split(':')[0]);
      postMessage({ id, out: call(path, body) });
    } catch (x) { postMessage({ id, out: JSON.stringify({ error: String(x.message || x).trim().split('\n').pop() }) }); }
    return true;
  });
};
