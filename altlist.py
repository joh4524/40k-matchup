"""其他軍表 App 的寫法 → GW 官方 App 的寫法（2026-12-28 使用者 TG868「修」：1,599 張比賽軍表有 141 張分數對不上）。
engine.parse_list 先照原樣讀，讀不完整才用這裡轉過的再讀一次，兩次裡總分比較接近的才採用，所以原本讀得好的軍表不受影響。
看得懂的寫法：New Recruit（Char1: 1x 名字 (80 pts): 武器）、[80 pts] 方括號、名字 ×10 (80 pts) 加「·」武器、
「首領 + 小隊 (合計)」、── 分隔線加 Weapons: 行、法文和西班牙文匯出（單位名用 data/unit_alias.json 對回英文）。
法文、西班牙文的武器名對不到英文，會用資料卡預設武器。"""
import copy, difflib, json, os, re, unicodedata

PT = r'(?:points?|pts?|puntos?|punti|punkte)\.?'
NUM = r'(\d{1,3}(?:[ .,]\d{3})|\d{1,4})'
UNIT = re.compile(r'^(?P<n>.+?)\s*[(\[]\s*' + NUM + r'\s*' + PT + r'\s*[)\]]\s*\*?\s*(?P<rest>.*)$', re.I)
# 比較隨便的寫法：名字 — 80 pts、名字 : 80 pts、80- 名字、名字. 80（單位名要完全對得上才算）
LOOSE = [re.compile(r'^(?P<n>.+?)\s*[—–:\-]\s*' + NUM + r'\s*' + PT + r'\s*(?P<rest>)$', re.I),
         re.compile(r'^(?P<n>.+?)\s*\.\s*(\d{2,3})\s*(?P<rest>)$')]
FIRST = re.compile(r'^(\d{2,3})\s*[-–]\s*([A-Za-z].+)$')
# 這些開頭的行就算後面有點數也不是單位
NOT_UNIT = re.compile(r'^\W*(?:enhancements?|upgrades?|optimi[sz]ations?|am[ée]liorations?|mejoras?|e|strike force|incursion|onslaught|force de frappe|fuerza de choque|'
                      r'army roster|detachments?|d[ée]tachements?|destacamentos?|total|army points|battle size|faction|configuration|factions? used)\b\s*[:(\[]?', re.I)
ENH = re.compile(r'^\W*(?:enhancements?|upgrades?|optimi[sz]ations?|am[ée]liorations?|mejoras?|E)\s*:\s*(.+)$', re.I)
GROUP = re.compile(r'^\W*(?:attached unit|unit[ée]e? attach[ée]e|unidad adjunta)\s*(?:\d+|[A-Z])\b(?!.*\()', re.I)
ROLE = re.compile(r'^\W*(?:attached as|attach[ée]e? en tant que|adjunt[ao] como)\s*:\s*(.+)$', re.I)
LEAD = re.compile(r'^\W*(leading|leads|supporting|supports|attached to)\s*:?\s+(.+)$', re.I)
SECTION = re.compile(r"^\W*(?:epic hero(?:es)?|characters?|battleline|infantry|mounted|vehicles?|monsters?|swarms?|beasts?|dedicated transports?|transports?|other datasheets?|allied units?|fortifications?|aircraft|walkers?|"
                     r"h[ée]ros [ée]piques?|personnages?|ligne|infanterie|v[ée]hicules?|autres fiches.*|transports? assign[ée]s?|"
                     r"h[ée]roes? [ée]picos?|personajes?|l[ií]nea(?: de batalla)?|infanter[ií]a|veh[ií]culos?|otras hojas.*|transportes? .*|unidades adjuntas|unit[ée]s attach[ée]es|attached (?:units|characters))\b[^()\[\]\d:]*(?:[(\[]\s*\d+\s*" + PT + r"\s*[)\]])?\s*:?\W*$", re.I)
PREFIX = re.compile(r'^[|\-\s]*(?:(?:Char|Batt|Infa|Vehi|Moun|Mons|Beas)\s*:|[A-Z][A-Za-z]{1,4}\s?\d+\s*:|[^\W\d][\w\'’éè ]{2,24} \d+\s*:)\s*')
TOTAL = [re.compile(r'(?:total|army points|points d.arm[ée]e)[^\n\d]{0,20}(\d[ .,]?\d{3})', re.I),
         re.compile(r'(\d[ .,]?\d{3})\s*/\s*\d[ .,]?\d{3}\s*' + PT, re.I),
         re.compile(r'[(\[]\s*(\d[ .,]?\d{3})\s*' + PT, re.I)]
WARLORD = re.compile(r'\bwarlord\b|seigneur de guerre|señor de la guerra', re.I)
SPACES = str.maketrans({'\u202f': ' ', '\u00a0': ' ', '\u2011': '-', '\t': ' ', '\r': None})


def value(s):
    return int(re.sub(r'\D', '', s))


def key(s):
    """比對用：去重音、標點、每個字尾的複數 s"""
    s = unicodedata.normalize('NFKD', (s or '').lower().replace('œ', 'oe').replace('’', '').replace("'", '')).encode('ascii', 'ignore').decode()
    ws = re.sub(r'[^a-z0-9]+', ' ', s).split()
    return ' '.join(w[:-1] if len(w) > 3 and w.endswith('s') and not w.endswith('ss') else w for w in ws)


def declared(text):
    """軍表自己寫的總分，找不到回 0。只看前 30 行。"""
    head = '\n'.join(text.translate(SPACES).split('\n')[:30])
    for rx in TOTAL:
        for m in rx.finditer(head):
            if 500 <= value(m[1]) <= 3100:
                return value(m[1])
    return 0


def split_gear(s):
    """逗號分開，括號裡的逗號不算"""
    return [x.strip(' .') for x in re.split(r',(?![^(\[]*[)\]])', s) if x.strip(' .')]


class Names:
    """單位名 → 官方英文名。官方名單＋法文、西班牙文、簡寫對照"""
    def __init__(self, db, folder):
        self.map = {}
        for v in db.byname.values():
            self.map.setdefault(key(v[0]['name']), v[0]['name'])
        try:
            with open(os.path.join(folder, 'unit_alias.json'), encoding='utf-8') as f:
                for a, n in json.load(f).items():
                    if key(n) in self.map:
                        self.map.setdefault(key(a), self.map[key(n)])
        except OSError:
            pass
        self.keys = list(self.map)
        self.enh = {key(r['name']) for rows in db.enh.values() for r in rows}

    def get(self, s, near=False):
        s = re.sub(r'\s*[\[(](?:warlord|legends|seigneur de guerre|\d+)[)\]]', '', s, flags=re.I).strip(' .:*-')
        k = key(s)
        short = re.sub(r'\s*\([^)]*\)?\s*$|\s+[A-D]$|\s+-\s+warlord$', '', s, flags=re.I)      # 名字後面的 (10)、A／B、- Warlord
        for x in (k, key(short), key(re.split(r'\s+with\s+', s, flags=re.I)[0])):
            if x in self.map:
                return self.map[x]
        if near and len(k) > 7:
            m = difflib.get_close_matches(k, self.keys, 1, 0.9)
            return self.map[m[0]] if m else None
        return None


def head(line, names):
    """這行是不是單位：回傳 ([(英文名, 模型數)], 點數, 後面的裝備文字)，不是回 None"""
    if NOT_UNIT.match(line):
        return None
    s = re.sub(r'^[^\w(\[]+', '', PREFIX.sub('', line))
    s = re.sub(r'^(?:\[[^\]\d]*\]|\(\+\d+\))\s*', '', s)
    s = re.sub(r'^(?:leads|leading)\s*:\s*', '', s, flags=re.I)
    m, strict = UNIT.match(s), True
    if not m:
        f = FIRST.match(s)
        m = LOOSE[0].match(s) or LOOSE[1].match(s) or (LOOSE[1].match(f'{f[2]}. {f[1]}') if f else None)
        strict = False
    if not m or not 0 < value(m[2]) < 1000:
        return None
    n, rest = m['n'].strip(), re.sub(r'^\s*(?:[:\-–·]\s*)+', '', m['rest']).strip()

    def one(x):
        c = re.match(r'^(\d+)\s*[x×]?\s*(?=[^\W\d]|\d+\s)(.+)$', x)
        k = 0
        if c:
            k, x = int(c[1]), c[2]
            c = re.match(r'^(\d+)\s+(.+)$', x)            # 2x3 Eightbound＝2 隊各 3 個
            if c:
                return names.get(c[2], strict), int(c[1]), k
        c = re.match(r'^(.+?)\s*[x×]\s*(\d+)$', x)
        if c:
            x, k = c[1], int(c[2])
        return names.get(x, strict), k, 1
    en = [one(n)]
    if not en[0][0] and ' + ' in n:
        en = [one(x) for x in n.split(' + ')]
    elif not en[0][0] and ': ' in n:                     # 名字: 裝備 (205 pts)
        en, rest = [one(n.split(': ', 1)[0])], n.split(': ', 1)[1]
    return (en, value(m[2]), rest) if all(x[0] for x in en) else None


def one_copy(text):
    """有人把同一張表貼兩次：後半和前半一樣就只留前半"""
    ls = [x for x in text.split('\n') if x.strip()]
    for k in range(max(13, len(ls) // 2 - 3), len(ls) // 2 + 4):
        if len({x.strip() for x in ls[:k]} ^ {x.strip() for x in ls[k:]}) <= 6 and len(ls) - k > 12:
            return '\n'.join(ls[:k])
    return text


def gear_items(s, count):
    """「3 with A, 2x B, C x3」→ [(數量, 名字)]。count＝這組幾個模型，沒寫數量的每個模型一把。"""
    out, per = [], None
    for part in split_gear(s):
        m = re.match(r'^(\d+)\s+(?:with|avec|con)\s+(.+)$', part, re.I)
        if m:
            per, part = int(m[1]), m[2]
        a = re.match(r'^(\d+)\s*[x×]\s*(.+)$', part) or None
        b = re.match(r'^(.+?)\s+[x×]\s*(\d+)$', part)
        n, nm = (int(a[1]), a[2]) if a else (int(b[2]), b[1]) if b else (per or count or 1, part)
        if a and per:
            n *= per
        nm = re.sub(r'\s*[(\[]\+?\d+\s*' + PT + r'[)\]]', '', nm, flags=re.I).strip()
        if nm and not re.fullmatch(r'warlord|seigneur de guerre|señor de la guerra', nm, re.I):
            out.append((n, nm))
    return out


def convert(text, db, folder):
    """轉成 GW App 的寫法。讀不出單位就回空字串。"""
    names = getattr(db, '_alt_names', None)
    if names is None:
        names = db._alt_names = Names(db, folder)
    units, top, group, left, cur, gid, prev = [], [], 0, 0, None, 0, None

    def add_gear(u, s, count=None):
        for n, nm in gear_items(s, count if count is not None else u['last'] or u['count']):
            if key(nm) in names.enh:
                u['enh'].append(nm)
            else:
                u['items'].append((1 if u['models'] else 0, n, nm))

    def sizes(n):
        sh = db.byname.get(engine_norm(n)) or [dict(costs=[])]
        return {int(m[1]): c for d, c in sh[0]['costs'] for m in [re.search(r'(\d+) models?', d)] if m}

    text = one_copy(re.sub(r'(?:.[\u0335\u0336]\s?)+', ' ', text.translate(SPACES)))      # 劃掉的字拿掉
    lines = text.split('\n')
    for no, raw in enumerate(lines):
        st = raw.strip()
        if not st:
            continue
        if GROUP.match(st):
            gid += 1
            group, left, cur = gid, 0, None
            continue
        piped = st.startswith('|')
        h = head(st, names)
        if h:
            en, pts, rest = h
            if len(en) > 1:                              # 「首領 + 小隊 (合計)」
                gid += 1
                nxt = next((x for x in (head(y.strip(), names) for y in lines[no + 1:no + 4]) if x), None)
                if nxt and len(nxt[0]) == 1 and nxt[0][0][0] == en[0][0]:      # 後面會再各列一次，這行只用來分組
                    group, left, cur = gid, len(en), None
                    continue
                body = [sizes(n).get(c or min(sizes(n), default=1), 0) for n, c, k in en[1:]]      # 只有合計：小隊照現行點數，剩下算首領的
                for (n, c, k), p in zip(en, [pts - sum(body)] + body):
                    units.append(dict(name=n, pts=p, count=c, items=[], maybe=set(), enh=[], models=False, last=0, lead=None, role='Bodyguard' if units and n == en[-1][0] else 'Leader', group=gid))
                units[-1]['role'], cur, prev = 'Bodyguard', None, None
                continue
            name, count, copies = en[0]
            sz = sizes(name)
            if copies == 1 and 2 <= count <= 3 and sz and (count < min(sz) or count > max(sz)) and pts % (5 * count) == 0:
                copies, count = count, 0                 # 「2x 名字 (合計)」：這個單位沒有 2 個模型的編制，是兩隊
            nested = bool(re.match(r'^\W*(?:leads|leading)\s*:', st, re.I))
            if (piped or nested) and prev:
                if not prev['group']:
                    gid += 1
                    prev['group'] = gid
                g = prev['group']
            else:
                g = group
            cur = dict(name=name, pts=pts // copies, count=count, items=[], maybe=set(), enh=[], models=False, last=0, lead=None, role='', group=g, wl=bool(WARLORD.search(st)))
            if piped or (nested and prev):
                (cur if piped else prev)['role'] = 'Leader'
            units.append(cur)
            if not piped:
                prev = cur
            if left:
                left -= 1
                group = group if left else 0
            if rest:
                add_gear(cur, rest)
            units += [copy.deepcopy(cur) for _ in range(copies - 1)]
            continue
        if SECTION.match(st) or re.match(r'^\W*[─━=]{2,}\s*[^\W\d][^\d(\[]*[─━=]{2,}$', st) or re.match(r'^\W*(?:unattached|other)\b[^()\[\]\d]*$', st, re.I):
            group, left, cur = 0, 0, None
            continue
        if cur is None:
            if not units:
                top.append(st)
            continue
        m = ROLE.match(st)
        if m:
            cur['role'] = 'Leader' if re.search(r'leader|support|meneur|appui|l[ií]der|apoyo', m[1], re.I) else 'Bodyguard'
            continue
        m = ENH.match(st)
        if m:
            cur['enh'].append(re.sub(r'\s*[(\[]\s*\+?\s*\d+\s*' + PT + r'\s*[)\]]', '', m[1], flags=re.I).strip())
            continue
        m = LEAD.match(st)
        if m:
            t = re.match(r'^(.+?)\s*(?:\[(\d+)\])?$', m[2].strip())
            if not (cur['lead'] and m[1].lower() == 'attached to') and names.get(t[1], True):
                cur['lead'] = (names.get(t[1], True), int(t[2] or 0))
            continue
        if re.match(r'^[-–—+=─_*]{4,}|^\W*(?:created with|cr[ée][ée] avec|exported with|\d+ */ *\d+)', st, re.I):
            cur = None
            continue
        body = re.sub(r'^(?:[•◦·*+└↳|]|-{1,3})\s*', '', st).strip()
        body = re.sub(r'^(?:weapons?|wargear|armes?|armas?)\s*:\s*', '\0', body, flags=re.I)
        if body.startswith('\0'):
            add_gear(cur, body[1:])
            continue
        if WARLORD.search(body):
            cur['wl'] = True
        if re.match(r'^(?:warlord|seigneur de guerre|señor de la guerra|.*keyword:|show/hide|this datasheet)', body, re.I):
            continue
        m = re.match(r'^(\d+)\s*(?:[x×]\s*|(?=\s))(.+)$', body)
        if re.match(r'^\d+\s+(?:with|avec|con)\s', body, re.I) or (m and ',' in m[2] and ':' not in m[2]) or (not m and ',' in body):
            add_gear(cur, body)
            continue
        n, nm = (int(m[1]), m[2]) if m else (1, body)
        mm = re.match(r'^([^:]+?)\s*:\s*(.+)$', nm)
        if mm and m:                                     # 「• 2x 模型: 武器、武器」
            cur['items'].append((0, n, mm[1]))
            cur['models'], cur['last'] = True, n
            add_gear(cur, mm[2], n)
            continue
        deep = bool(re.match(r'^\s*◦', raw))
        is_model = not deep and names_model(cur, nm, db)
        if is_model and m:
            cur['models'], cur['last'] = True, n
        # 已經有模型行之後，不是模型的都算那組模型的裝備（旗、感應器這類不能多算成一隻）
        cur['items'].append((1 if deep or (cur['models'] and not is_model) else 0, n, nm))
        if m and not deep and not is_model and not is_gear(cur, nm, db):
            cur['maybe'].add(len(cur['items']) - 1)      # 可能是隊長（Obsessionist 這種名字資料卡沒有），輸出時看編制人數決定
    if not units:
        return ''
    # New Recruit 的「Leading Genestealers[2]」：找名單裡第 2 隊同名單位
    for u in units:
        if not u['lead'] or u['group']:
            continue
        same = [x for x in units if x['name'] == u['lead'][0] and x is not u]
        if not same:
            continue
        i = u['lead'][1]
        t = same[i - 1] if 0 < i <= len(same) else next((x for x in same if not x['group']), same[0])
        if not t['group']:
            gid += 1
            t['group'], t['role'] = gid, 'Bodyguard'
        u['group'], u['role'] = t['group'], 'Leader'
    out = [f'Army ({declared(text) or sum(u["pts"] for u in units)} Points)', '']
    for l in top:                                        # 陣營名單獨一行，engine 才認得；其他表頭留著給分隊名比對
        for part in [l] + re.split(r'\s+[-–—|]\s+|:\s*', l):
            f = re.sub(r'^\W+|\W+$', '', part)
            if engine_norm(f) in db.factions:
                out.insert(1, f)
        l = re.sub(r'[(\[].*?[)\]]', ' ', l).strip(' +')
        if l and not re.search(r'\d{3}', l):
            out.append('  ' + l)
    order = [u for u in units if not u['group']]
    groups = {}
    for u in units:
        if u['group']:
            groups.setdefault(u['group'], []).append(u)
    def emit(u):
        out.append(f'{u["name"]} ({u["pts"]} Points)')
        if u.get('wl'):
            out.append('  • Warlord')
        if u['role']:
            out.append(f'  • Attached as: {u["role"]}')
        items = u['items']
        is_mod = [l == 0 and (names_model(u, nm, db) or bool(k not in u['maybe'] and items[k + 1:k + 2] and items[k + 1][0] == 1)) for k, (l, n, nm) in enumerate(items)]
        total, z = sum(items[k][1] for k in range(len(items)) if is_mod[k]), sizes(u['name'])
        cap = {u['count']} if u['count'] > 1 else set(z)
        lead_ = next((k for k in sorted(u['maybe']) if not is_mod[k] and total and total not in cap and total + items[k][1] in cap), None)
        if lead_ is not None:
            items = items[:lead_] + [(0,) + items[lead_][1:]] + items[lead_ + 1:]
            is_mod[lead_] = True
        first = next((k for k, x in enumerate(is_mod) if x), None)
        if first:                                        # 模型前面先列的旗、感應器：移到第一組模型底下
            items = [items[first]] + [(1, n, nm) for l, n, nm in items[:first]] + items[first + 1:]
            is_mod = [True] + [False] * first + is_mod[first + 1:]
        if not u['count'] and first is None and len(items) == 0:
                                                         # 完全沒寫幾個模型：用最接近的點數猜（軍表可能是舊點數）
            if z:
                u['count'] = min(z, key=lambda k: abs(z[k] - u['pts']))
        mods = [items[k][1] for k in range(len(items)) if is_mod[k]]
        if u['count'] > 1 and sum(mods) != u['count']:    # 模型數跟「10x 名字」寫的對不起來：整隊當一組，裝備照列
            out.append(f'  • {u["count"]}x {u["name"]}')
            items = [(1, n, nm) for l, n, nm in items if not (l == 0 and names_model(u, nm, db))]
        for l, n, nm in items:
            out.append(('      ◦ ' if l else '  • ') + f'{n}x {nm}')
        for e in u['enh']:
            out.append(f'  • Enhancements: {e}')
        out.append('')
    for i, us in enumerate(groups.values(), 1):
        if len(us) > 1 and not any(u['role'] == 'Leader' for u in us):       # 沒寫誰帶誰：角色是首領，其他是小隊
            for u in us:
                sh = db.byname.get(engine_norm(u['name']))
                u['role'] = 'Leader' if sh and 'CHARACTER' in sh[0]['kw'] else 'Bodyguard'
        out.append(f'Attached Unit {i}')
        out.append('')
        for u in us:
            emit(u)
    out.append('OTHER DATASHEETS')
    out.append('')
    for u in order:
        emit(u)
    return '\n'.join(out)


def engine_norm(s):
    return re.sub(r'\s+', ' ', s.replace('’', "'").replace('‘', "'")).strip().lower()


def is_gear(u, nm, db):
    sheet = db.byname[engine_norm(u['name'])][0] if engine_norm(u['name']) in db.byname else None
    k = key(nm)
    return bool(sheet) and (any(key(w['base']) == k for w in sheet['weapons']) or any(key(a['name']) == k for a in sheet['abil_all']))


def names_model(u, nm, db):
    """這行是模型（不是武器）：跟資料卡的模型名對得上"""
    sheet = db.byname[engine_norm(u['name'])][0] if engine_norm(u['name']) in db.byname else None
    if not sheet:
        return False
    k = key(re.sub(r'\s+w/.*$', '', nm))
    if any(key(w['base']) == k for w in sheet['weapons']) or any(key(a['name']) == k for a in sheet['abil_all']):
        return False
    if re.match(r'^(?:player|agent|voidreaver|voidscarred|warlock)s?\b', nm, re.I):
        return True
    return any(key(m['name']) in k or k in key(m['name']) for m in sheet['models']) or k in key(u['name'])
