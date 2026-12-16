#!/usr/bin/env python3
"""Build multi-pack observatory SQLite from raw Fair responses + on-chain logs + reuse catalogue."""
import argparse, ctypes, gzip, json, os, re, sqlite3, sys, time, hashlib, unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get('MULTI_PACK_ROOT', '/home/alex/slowmoonship/TCGCard/multi-pack-evidence'))
OLD_CAT = Path('/home/alex/slowmoonship/pokemon-card-observatory/data/processed/renaiss-r3/catalogue.sqlite')
OLD_FACES = Path('/home/alex/slowmoonship/TCGCard/ops-release/config/faces.json')
OLD_REGISTRY = Path('/home/alex/slowmoonship/TCGCard/binance-v1-evidence/round2/card-image-registry.json')
PROXY = '0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f'
NFT = '0xf8646a3ca093e97bb404c3b25e675c0394dd5b30'
CHAIN_ID = 56
BINANCE_CHANNEL = '0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501'

# ---- fast keccak ----
_lib = ctypes.CDLL(str(Path(__file__).resolve().parent / 'libkeccak.so'))
_lib.keccak256.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
def keccak(b: bytes) -> bytes:
    out = ctypes.create_string_buffer(32)
    _lib.keccak256(b, len(b), out)
    return out.raw

def word(v) -> bytes:
    return (int(v, 0) if isinstance(v, str) else int(v)).to_bytes(32, 'big')

def compute_root(cards):
    """OpenZeppelin SimpleMerkleTree root over (tokenId, salt, valueInUsd) sorted tokenId ASC."""
    cs = sorted(cards, key=lambda c: int(c['tokenId']))
    n = len(cs)
    leaves = [keccak(word(c['tokenId']) + word(c['merkleSalt']) + word(c['valueInUsd'])) for c in cs]
    tree = [b''] * (2 * n - 1)
    for i, l in enumerate(leaves):
        tree[len(tree) - 1 - i] = l
    def node(a, b):
        return keccak(a + b if int.from_bytes(a, 'big') < int.from_bytes(b, 'big') else b + a)
    for i in range(len(tree) - 1 - n, -1, -1):
        tree[i] = node(tree[2*i+1], tree[2*i+2])
    return '0x' + tree[0].hex(), leaves

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    s = s.lower().replace('’', "'")
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()

SETPAT = re.compile(r'^(?P<issuer>[A-Za-z0-9]+)\s+(?P<grade>[0-9]+(?:\.[0-9]+)?)\s*(?P<grade_label>.*?)\s+(?P<year>(?:19|20)\d{2})\s+(?P<rest>.*)$')
LANGS = [('simplified chinese', 'zh-cn'), ('traditional chinese', 'zh-tw'), ('japanese', 'ja'),
         ('chinese', 'zh'), ('korean', 'ko'), ('thai', 'th'), ('indonesian', 'id'), ('english', 'en')]
NUMNAME = re.compile(r'^#\s*(\S+)\s+(.+)$')

def parse_title(full_name, set_name, display_name):
    out = dict(issuer=None, grade=None, grade_label=None, year=None, language=None,
               franchise=None, series_name=None, card_number=None, card_name=None, parse_status='raw')
    m = SETPAT.match(set_name or '')
    if not m:
        return out
    out.update(issuer=m.group('issuer'), grade=float(m.group('grade')) if '.' in m.group('grade') else int(m.group('grade')),
               grade_label=m.group('grade_label').strip(), year=int(m.group('year')))
    rest = m.group('rest').strip()
    rn = norm(rest)
    if rn.startswith('pokemon') or rn.startswith('pokemon card'):
        out['franchise'] = 'pokemon'
        toks = rest.split()
        # first token may be "Pokémon" / "Pokemon"
        rest2 = ' '.join(toks[1:])
        low = rest2.lower()
        lang = 'en'
        for word_, code in LANGS:
            if low.startswith(word_ + ' '):
                lang = code; rest2 = rest2[len(word_)+1:]; break
        out['language'] = lang
        out['series_name'] = rest2.strip()
        # card number/name: prefer displayName; fallback parse full name tail
        dm = NUMNAME.match((display_name or '').strip())
        if dm:
            out['card_number'] = dm.group(1); out['card_name'] = dm.group(2).strip()
        else:
            mm = re.search(r'#\s*(\S+)\s+(.+)$', full_name or '')
            if mm:
                out['card_number'] = mm.group(1); out['card_name'] = mm.group(2).strip()
        out['parse_status'] = 'ok' if out['series_name'] and out['card_number'] and out['card_name'] else 'partial'
    else:
        # non-Pokemon franchise (One Piece, etc.): parse language and series generically
        toks = rest.split()
        franchise = toks[0] if toks else 'other'
        out['franchise'] = 'one-piece' if norm(' '.join(toks[:2])).startswith('one piece') else 'other'
        rest2 = rest
        if out['franchise'] == 'one-piece':
            rest2 = ' '.join(toks[2:]) if len(toks) > 2 else rest
            if rest2.lower().startswith('card game '): rest2 = rest2[10:]
        low = rest2.lower(); lang = 'en'
        for word_, code in LANGS:
            if low.startswith(word_ + ' '):
                lang = code; rest2 = rest2[len(word_)+1:]; break
        out['language'] = lang
        out['series_name'] = rest2.strip() or rest
        dm = NUMNAME.match((display_name or '').strip())
        if dm:
            out['card_number'] = dm.group(1); out['card_name'] = dm.group(2).strip()
        else:
            mm = re.search(r'#\s*(\S+)\s+(.+)$', full_name or '')
            if mm:
                out['card_number'] = mm.group(1); out['card_name'] = mm.group(2).strip()
        out['parse_status'] = 'ok' if out['language'] and out['card_number'] and out['card_name'] else 'partial'
    return out

def norm_num(s):
    if not s: return None
    s = str(s).strip()
    if s.isdigit(): return str(int(s))
    m = re.match(r'^([A-Za-z]+)0*(\d+)$', s)
    if m: return m.group(1).upper() + m.group(2)
    return s.upper()

def series_code_from_name(name):
    if not name: return 'unknown'
    first = name.strip().split(' ')[0].split(':')[0]
    # codes like SV4K-..., M2-..., CSM2A, S-P-..., SV-P-...
    if '-' in first and len(first) <= 14:
        base = first.split('-')[0]
        if base and re.fullmatch(r'[A-Za-z0-9.]+', base):
            # preserve suffix letter codes for S-P / SV-P
            if base.endswith('P') and name.upper().startswith('S-P'): return 's-p'
            return base.lower()
    if re.fullmatch(r'[A-Za-z0-9]{1,8}', first):
        return first.lower()
    return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40] or 'unknown'

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=str(ROOT))
    ap.add_argument('--skip-merkle', action='store_true')
    ap.add_argument('--rebuild', action='store_true', help='rebuild the observatory SQLite from all cached raw sets')
    ap.add_argument('--metrics-out', default='')
    args = ap.parse_args()
    root = Path(args.root)
    db_path = root / 'db' / 'observatory.sqlite'
    rebuild = bool(args.rebuild) or not db_path.exists()
    if rebuild:
        if db_path.exists(): db_path.unlink()
        for suf in ('-wal', '-shm'):
            p = Path(str(db_path) + suf)
            if p.exists(): p.unlink()
    else:
        # Recover any stale WAL from a previous interrupted process.
        pass
    out = sqlite3.connect(db_path, timeout=120)
    out.execute('PRAGMA journal_mode=WAL')
    out.execute('PRAGMA synchronous=NORMAL')
    # schema
    out.executescript('''
    CREATE TABLE IF NOT EXISTS packs(pack_id TEXT PRIMARY KEY, fair_name TEXT, dune_name TEXT, name_zh TEXT, kind TEXT,
      price_usdt REAL, expected_value_usd REAL, pack_type TEXT, stage TEXT, active_from TEXT, active_until TEXT,
      gacha_url TEXT, fair_image_url TEXT, tiers_json TEXT, official_tier_chances_json TEXT, official_chances_observed_at TEXT,
      notes TEXT);
    CREATE TABLE IF NOT EXISTS sets(pack_id TEXT NOT NULL, set_id INTEGER NOT NULL, status TEXT, card_count INTEGER,
      merkle_root_served TEXT, merkle_root_recomputed TEXT, root_match INTEGER,
      genesis_algorithm TEXT, genesis_attempts INTEGER, genesis_trigger_time TEXT, genesis_block INTEGER,
      genesis_block_hash TEXT, genesis_proof TEXT, genesis_pubkey TEXT,
      raw_file TEXT, raw_sha256 TEXT, collected_at TEXT,
      slot_count INTEGER, witness_count INTEGER, witness_chain_matched INTEGER, witness_block_mismatch INTEGER,
      first_checkout_id INTEGER, last_checkout_id INTEGER,
      chain_first_block INTEGER, chain_last_block INTEGER, chain_first_day TEXT, chain_last_day TEXT,
      channels_json TEXT, parse_errors INTEGER, merkle_verify_error TEXT,
      PRIMARY KEY(pack_id, set_id));
    CREATE TABLE IF NOT EXISTS active_sets(pack_id TEXT, set_id INTEGER, merkle_root TEXT, algorithm TEXT, captured_at TEXT,
      PRIMARY KEY(pack_id,set_id));
    CREATE TABLE IF NOT EXISTS slots(pack_id TEXT NOT NULL, set_id INTEGER NOT NULL, slot_index INTEGER NOT NULL, slot_uid TEXT NOT NULL,
      token_id TEXT NOT NULL, tier TEXT, value_minor INTEGER, merkle_salt TEXT,
      checkout_id INTEGER, witness_block_hash TEXT, randomness TEXT, proof TEXT, pubkey TEXT,
      name TEXT, set_name TEXT, display_name TEXT, image_url TEXT,
      issuer TEXT, grade REAL, grade_label TEXT, year INTEGER, language TEXT, franchise TEXT,
      series_name TEXT, series_key TEXT, card_number TEXT, card_number_norm TEXT, card_name TEXT,
      printing_key TEXT, matched_catalogue INTEGER, matched_face INTEGER,
      species_dex TEXT, species_basis TEXT, parse_status TEXT,
      chain_matched INTEGER, chain_block_number INTEGER, chain_channel TEXT, chain_unit_wei TEXT,
      chain_buyer TEXT, chain_tx_hash TEXT,
      PRIMARY KEY(pack_id, set_id, slot_index));
    CREATE TABLE IF NOT EXISTS printings(printing_key TEXT PRIMARY KEY, language TEXT, franchise TEXT, series_name TEXT,
      series_key TEXT, card_number TEXT, card_name TEXT, matched_catalogue_id TEXT, matched_face INTEGER,
      first_year INTEGER, is_provisional INTEGER, slot_appearances INTEGER, distinct_nfts INTEGER,
      min_value_minor INTEGER, max_value_minor INTEGER);
    CREATE TABLE IF NOT EXISTS printing_species(printing_key TEXT NOT NULL, dex INTEGER NOT NULL, species_name TEXT, basis TEXT,
      PRIMARY KEY(printing_key, dex));
    CREATE TABLE IF NOT EXISTS species(dex INTEGER PRIMARY KEY, en TEXT, zh_cn TEXT, ja TEXT);
    CREATE TABLE IF NOT EXISTS coverage_notes(note_key TEXT PRIMARY KEY, note TEXT);
    ''')
    out.execute('CREATE INDEX IF NOT EXISTS idx_slots_token ON slots(token_id)')
    out.execute('CREATE INDEX IF NOT EXISTS idx_slots_printing ON slots(printing_key)')
    out.execute('CREATE INDEX IF NOT EXISTS idx_slots_checkout ON slots(pack_id, checkout_id)')

    existing_sets = set((r[0].lower(), int(r[1])) for r in out.execute('SELECT pack_id, set_id FROM sets'))
    existing_meta = {}
    if not rebuild:
        existing_meta['sets'] = out.execute('SELECT count(*) FROM sets').fetchone()[0]
        existing_meta['slots'] = out.execute('SELECT count(*) FROM slots').fetchone()[0]
        existing_meta['printings'] = out.execute('SELECT count(*) FROM printings').fetchone()[0]

    # species registry from existing catalogue
    old = sqlite3.connect(f'file:{OLD_CAT}?mode=ro', uri=True)
    species_rows = old.execute('SELECT dex, en, zh_cn, ja FROM species').fetchall()
    out.executemany('INSERT OR IGNORE INTO species VALUES (?,?,?,?)', species_rows)
    species_name_to_dex = {}
    for dex, en, zh, ja in species_rows:
        if en:
            k = norm(en)
            if k: species_name_to_dex[k] = (dex, en)
    # normalized species tokens sorted longest
    species_tokens = []
    for k, (dex, en) in species_name_to_dex.items():
        toks = k.split()
        if toks: species_tokens.append((toks, dex, en))
    species_tokens.sort(key=lambda x: -len(x[0]))

    # existing catalogue title -> printing map (from occurrence candidate_printing_id)
    cat_printing = {}
    for sid, lang, code, sname, num, names_json, year in old.execute('SELECT id,language,series_code,series_name,card_number,catalogue_names_json,release_year FROM printing'):
        cat_printing[sid] = dict(id=sid, language=lang, series_code=code, series_name=sname, number=num,
                                 names=json.loads(names_json or '{}'), year=year)
    existing_titles = {}
    for label, title, cand in old.execute("SELECT source_set_label, source_title, candidate_printing_id FROM occurrence WHERE candidate_printing_id IS NOT NULL"):
        p = parse_title('', label, title)
        if p['parse_status'] == 'ok' and cand in cat_printing:
            existing_titles[(p['language'], norm(p['series_name']), norm_num(p['card_number']), norm(p['card_name']))] = cand
    # existing token -> printing and species
    existing_token_printing = {}
    for token, pid in old.execute("SELECT token_id, printing_id FROM asset WHERE printing_id IS NOT NULL"):
        existing_token_printing[str(token)] = pid
    existing_printing_species = defaultdict(list)
    for pid, dex in old.execute("SELECT a.printing_id, os.dex FROM asset a JOIN occurrence_species os ON os.asset_id=a.id WHERE a.printing_id IS NOT NULL"):
        if dex not in existing_printing_species[pid]: existing_printing_species[pid].append(dex)
    # In incremental mode, reuse identities already assigned in the existing DB
    # (including provisional title-parsed editions) in addition to the old catalogue.
    if not rebuild:
        for token, pk in out.execute("SELECT DISTINCT token_id, printing_key FROM slots WHERE printing_key IS NOT NULL"):
            existing_token_printing.setdefault(str(token), pk)
        # Rebuild title lookup from existing slot identities for newly encountered slots.
        for r in out.execute("SELECT DISTINCT printing_key, language, series_name, card_number, card_name, matched_catalogue FROM slots WHERE printing_key IS NOT NULL AND parse_status='ok'"):
            pk0 = r[0]
            key = (r[1] or 'xx', norm(r[2] or ''), norm_num(r[3] or ''), norm(r[4] or ''))
            if key not in existing_titles:
                existing_titles[key] = pk0
        for r in out.execute("SELECT DISTINCT printing_key, dex FROM printing_species"):
            existing_printing_species[r[0]].append(r[1])
    old.close()
    faces = json.loads(OLD_FACES.read_text()) if OLD_FACES.exists() else {}
    printings = {}  # printing_key -> record
    printing_species_rows = {}
    if not rebuild:
        for r in out.execute("""SELECT printing_key, language, franchise, series_name, series_key,
                                       card_number, card_name, matched_catalogue_id, matched_face,
                                       first_year, is_provisional FROM printings"""):
            pk0 = r[0]
            printings[pk0] = dict(
                printing_key=pk0, language=r[1], franchise=r[2], series_name=r[3], series_key=r[4],
                card_number=r[5], card_name=r[6], matched_catalogue_id=r[7], matched_face=r[8],
                first_year=r[9], is_provisional=r[10], matched_catalogue=bool(r[7]))

    def assign_printing(parsed, token_id):
        lang = parsed['language'] or 'xx'; fkey = parsed['franchise'] or 'other'
        num = parsed['card_number']; cname = parsed['card_name'] or ''
        sn = parsed['series_name'] or ''
        key_tuple = (lang, norm(sn), norm_num(num), norm(cname))
        pid = None
        if token_id in existing_token_printing:
            pid = existing_token_printing[token_id]
        elif key_tuple in existing_titles:
            pid = existing_titles[key_tuple]
        if pid and pid in cat_printing:
            cp = cat_printing[pid]
            return pid, 1, 1 if pid in faces else 0, cp['series_code']
        # provisional identity
        code = series_code_from_name(sn)
        nnum = norm_num(num) or 'na'
        pk = f'{lang}:{code}:{nnum}'
        # avoid collision with different card name
        if pk in printings and norm(printings[pk]['card_name']) != norm(cname):
            pk = f"{pk}:{re.sub(r'[^a-z0-9]+','-',norm(cname))[:24]}"
        if pk in cat_printing and norm(cat_printing[pk]['names'].get('en','')) == norm(cname):
            return pk, 1, 1 if pk in faces else 0, cat_printing[pk]['series_code']
        return pk, 0, 0, code

    def match_species(card_name):
        if not card_name: return [], 'no_name'
        toks = norm(card_name).split()
        if not toks: return [], 'no_name'
        found = []
        i = 0
        # scan token positions; prefer longest species at each position, non-overlapping
        while i < len(toks):
            hit = None
            for sp_toks, dex, en in species_tokens:
                L = len(sp_toks)
                if toks[i:i+L] == sp_toks:
                    hit = (dex, en, L); break
            if hit:
                dex, en, L = hit
                if dex not in [x[0] for x in found]: found.append((dex, en))
                i += L
            else:
                i += 1
        return found, ('exact_species_name' if found else 'no_species_match')

    # pack metadata
    gacha = json.loads((root / 'raw/gacha-pack-meta.json').read_text()) if (root / 'raw/gacha-pack-meta.json').exists() else {'pages': {}}
    fair_packs = json.loads((root / 'raw/fair/packs.json').read_text())['packs'] if (root / 'raw/fair/packs.json').exists() else []
    # Optional curated registry (dune names etc.)
    curated = {}
    cur_path = root / 'raw/pack-registry-curated.json'
    if cur_path.exists():
        for r in json.loads(cur_path.read_text()).get('packs', []): curated[r['pack_id']] = r
    gacha_by_pid = {v.get('onChainPackId'): v for v in gacha['pages'].values() if v.get('onChainPackId')}
    for p in fair_packs:
        pid = p['onChainPackId'].lower()
        g = gacha_by_pid.get(pid, {})
        c = curated.get(pid, {})
        out.execute('INSERT OR REPLACE INTO packs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
            pid, p.get('name'), c.get('dune_name'), c.get('name_zh'), c.get('kind'),
            g.get('price_usdt') if g else c.get('price_usdt'), g.get('expected_value_usd'),
            g.get('packType'), g.get('stage') or c.get('stage'), g.get('activeFrom'), g.get('activeUntil'),
            g.get('url'), p.get('imageUrl'), json.dumps(g.get('tiersConfig') or p.get('tiers'), ensure_ascii=False),
            json.dumps((g.get('official_tier_chances') or {}).get('tiers'), ensure_ascii=False) if g.get('official_tier_chances') else None,
            gacha.get('fetched_at'), c.get('notes')))
    # also packs only in curated but no Fair data (historical)
    for pid, c in curated.items():
        exists = out.execute('SELECT 1 FROM packs WHERE pack_id=?', (pid,)).fetchone()
        if not exists:
            g = gacha_by_pid.get(pid, {})
            out.execute('INSERT OR REPLACE INTO packs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                pid, c.get('fair_name'), c.get('dune_name'), c.get('name_zh'), c.get('kind'),
                c.get('price_usdt'), g.get('expected_value_usd'), c.get('pack_type'), c.get('stage'),
                c.get('active_from'), c.get('active_until'), c.get('gacha_url'), None, None,
                json.dumps(c.get('official_tier_chances'), ensure_ascii=False) if c.get('official_tier_chances') else None,
                gacha.get('fetched_at'), c.get('notes')))
    out.commit()

    chain_db = sqlite3.connect(root / 'db/checkout.sqlite', timeout=120) if (root / 'db/checkout.sqlite').exists() else None
    chain_day = {}
    if chain_db:
        # load day boundaries if present
        try:
            for day, start_block in chain_db.execute('SELECT day, first_block FROM day_boundaries'):
                chain_day[day] = start_block
        except Exception: pass
    def block_to_day(bn):
        if not chain_day or bn is None: return None
        items = sorted(chain_day.items())
        ans = None
        for day, sb in items:
            if sb <= bn: ans = day
            else: break
        return ans

    # load lists meta (active sets + sold counts). Active/sealed sets are a
    # current snapshot, so replace prior active rows with the refreshed lists.
    metas = {}
    out.execute('DELETE FROM active_sets')
    for mfile in sorted((root / 'raw/fair/lists').glob('*/meta.json')):
        meta = json.loads(mfile.read_text())
        metas[meta['pack']['onChainPackId'].lower()] = meta
        for a in meta.get('active', []):
            out.execute('INSERT OR REPLACE INTO active_sets VALUES (?,?,?,?,?)',
                        (meta['pack']['onChainPackId'].lower(), a['setId'], a.get('merkleRoot'), a.get('algorithm'), meta.get('fetched_at') or now_iso()))

    # process only set details not already ingested. Existing archived sets are
    # reused; newly completed sets are verified (Merkle recomputation) and added.
    files = sorted((root / 'raw/fair/sets').glob('*/*.json.gz'))
    pending = []
    for fp in files:
        try:
            sid_str = fp.name[:-8] if fp.name.endswith('.json.gz') else fp.stem
            sid = int(sid_str)
        except Exception:
            continue
        pid_key = fp.parent.name.lower()
        if (pid_key, sid) not in existing_sets:
            pending.append(fp)
    files = pending
    t0 = time.time(); total_slots = 0; total_sets = 0; merkle_ok = 0; merkle_bad = 0
    print(f'[build] mode={"rebuild" if rebuild else "incremental"} pending_new_sets={len(files)}', flush=True)
    for fi, fp in enumerate(files):
        raw_bytes = fp.read_bytes()
        data = json.loads(gzip.decompress(raw_bytes))
        pack_id = fp.parent.name.lower()
        s = data['set']; set_id = s['setId']; cards = s.get('cards') or []
        if (pack_id, int(set_id)) in existing_sets:
            continue
        card_map = {c['tokenId']: c for c in (data.get('cards') or [])}
        root_served = (s.get('merkleRoot') or '').lower() or None
        root_recomp = None; root_match = None; merkle_err = None
        if cards and all(c.get('tokenId') and c.get('merkleSalt') and c.get('valueInUsd') is not None for c in cards) and not args.skip_merkle:
            try:
                root_recomp, _ = compute_root(cards)
                root_match = 1 if root_served and root_recomp == root_served else 0
            except Exception as e:
                merkle_err = f'{type(e).__name__}: {e}'
        elif not root_served:
            merkle_err = 'no merkleRoot served (legacy set)'
        if root_match == 1: merkle_ok += 1
        elif root_match == 0: merkle_bad += 1
        gen = s.get('genesis') or {}
        collected = datetime.fromtimestamp(fp.stat().st_mtime, timezone.utc).isoformat(timespec='seconds')
        sha = hashlib.sha256(raw_bytes).hexdigest()
        # slots
        slot_rows = []
        set_species_pairs = []
        set_new_printings = set()
        witness = 0; wmatch = 0; wmis = 0; parse_errors = 0
        checkout_ids = []; channel_counter = Counter()
        first_block = last_block = None
        for idx, c in enumerate(cards):
            token_id = str(c['tokenId'])
            cm = card_map.get(c['tokenId'], {})
            parsed = parse_title(cm.get('name',''), cm.get('setName',''), cm.get('displayName',''))
            if parsed['parse_status'] != 'ok': parse_errors += 1
            pk, matched_cat, matched_face, code = assign_printing(parsed, token_id)
            # merge species info
            sp_rows = []
            if pk in printings and printings[pk].get('matched_catalogue'):
                pass
            if matched_cat and pk in existing_printing_species:
                sp_rows = [(dex, None, 'existing_catalogue') for dex in existing_printing_species[pk]]
            else:
                found, basis = match_species(parsed['card_name'])
                sp_rows = [(dex, en, basis) for dex, en in found]
            if pk not in printings:
                printings[pk] = dict(printing_key=pk, language=parsed['language'], franchise=parsed['franchise'],
                    series_name=parsed['series_name'], series_key=code, card_number=parsed['card_number'],
                    card_name=parsed['card_name'], matched_catalogue_id=pk if matched_cat else None,
                    matched_face=matched_face, first_year=parsed['year'], is_provisional=0 if matched_cat else 1,
                    matched_catalogue=matched_cat)
                set_new_printings.add(pk)
            for dex, en, basis in sp_rows:
                if (pk, dex) not in printing_species_rows:
                    printing_species_rows[(pk, dex)] = (pk, dex, en, basis)
                    set_species_pairs.append((pk, dex, en, basis))
            species_dex = ','.join(str(dex) for dex, _, _ in sp_rows) or None
            species_basis = sp_rows[0][2] if sp_rows else 'no_species_match'
            di = c.get('drawInfo')
            ch_id = None; w_hash = None; rnd = None; proof = None; pub = None
            chain_matched = 0; cblock = None; cchan = None; cunit = None; cbuyer = None; ctx = None
            if di:
                witness += 1
                ch_id = di.get('checkoutId'); w_hash = (di.get('blockHash') or '').lower() or None
                rnd = di.get('randomness'); proof = di.get('proof'); pub = di.get('publicKeyHex')
                checkout_ids.append(ch_id)
                if chain_db and ch_id is not None:
                    r = chain_db.execute('SELECT block_number, channel, unit_wei, buyer, tx_hash, block_hash, NULL FROM checkout WHERE pack_id=? AND draw_id=?', (pack_id, str(ch_id))).fetchone()
                    if r:
                        cblock, cchan, cunit, cbuyer, ctx, cbh, cts = r
                        chain_matched = 1; channel_counter[cchan] += 1
                        if w_hash and cbh and w_hash != cbh:
                            wmis += 1
                        else:
                            wmatch += 1
                        if first_block is None or cblock < first_block: first_block = cblock
                        if last_block is None or cblock > last_block: last_block = cblock
                    else:
                        wmis += 1
            slot_uid = f'{CHAIN_ID}:{PROXY}:{pack_id}:{root_served or ("set-"+str(set_id))}:{idx}'
            slot_rows.append((pack_id, set_id, idx, slot_uid, token_id, str(c.get('tier')) if c.get('tier') is not None else None,
                c.get('valueInUsd'), c.get('merkleSalt'), ch_id, w_hash, rnd, proof, pub,
                cm.get('name'), cm.get('setName'), cm.get('displayName'), cm.get('imageUrl'),
                parsed['issuer'], parsed['grade'], parsed['grade_label'], parsed['year'], parsed['language'],
                parsed['franchise'], parsed['series_name'], code, parsed['card_number'], norm_num(parsed['card_number']),
                parsed['card_name'], pk, matched_cat, matched_face, species_dex, species_basis, parsed['parse_status'],
                chain_matched, cblock, cchan, cunit, cbuyer, ctx))
        out.executemany('''INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', slot_rows)
        total_slots += len(slot_rows); total_sets += 1
        out.execute('''INSERT INTO sets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
            pack_id, set_id, s.get('status'), s.get('cardCount'), root_served, root_recomp, root_match,
            gen.get('algorithm'), gen.get('attempts'), gen.get('triggerTime'), gen.get('blockNumber'),
            (gen.get('blockHash') or '').lower() or None, gen.get('proof'), gen.get('publicKeyHex'),
            str(fp.relative_to(root)), sha, collected, len(cards), witness, wmatch, wmis,
            min(checkout_ids) if checkout_ids else None, max(checkout_ids) if checkout_ids else None,
            first_block, last_block, block_to_day(first_block), block_to_day(last_block),
            json.dumps(dict(channel_counter)), parse_errors, merkle_err))
        if set_new_printings:
            out.executemany('INSERT OR REPLACE INTO printings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', [
                (pk, printings[pk]['language'], printings[pk]['franchise'], printings[pk]['series_name'],
                 printings[pk]['series_key'], printings[pk]['card_number'], printings[pk]['card_name'],
                 printings[pk]['matched_catalogue_id'], printings[pk]['matched_face'], printings[pk]['first_year'],
                 printings[pk]['is_provisional'], 0, 0, None, None)
                for pk in sorted(set_new_printings)
            ])
        if set_species_pairs:
            out.executemany('INSERT OR REPLACE INTO printing_species VALUES (?,?,?,?)', set_species_pairs)
        existing_sets.add((pack_id, int(set_id)))
        out.commit()
        if (fi + 1) % 200 == 0:
            print(f'[build] sets={fi+1}/{len(files)} slots={total_slots} merkle_ok={merkle_ok} bad={merkle_bad} elapsed={time.time()-t0:.0f}s', flush=True)
    # write printings with aggregates
    out.executemany('INSERT OR REPLACE INTO printing_species VALUES (?,?,?,?)', list(printing_species_rows.values()))
    print('computing printing aggregates...', flush=True)
    for row in out.execute('''SELECT printing_key, count(*), count(distinct token_id), min(value_minor), max(value_minor), min(year)
                              FROM slots WHERE printing_key IS NOT NULL GROUP BY printing_key'''):
        pk, apps, nfts, vmin, vmax, yr = row
        pr = printings.get(pk)
        if not pr: continue
        out.execute('INSERT OR REPLACE INTO printings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
            pk, pr['language'], pr['franchise'], pr['series_name'], pr['series_key'], pr['card_number'],
            pr['card_name'], pr['matched_catalogue_id'], pr['matched_face'], yr or pr['first_year'],
            pr['is_provisional'], apps, nfts, vmin, vmax))
    out.commit()
    # coverage notes
    notes = {
        'reference_value_time': 'Fair set detail serves valueInUsd (integer USD cents) without a per-card valuation timestamp; local collected_at is file fetch time.',
        'set_effective_time': 'genesis.triggerTime is the set creation trigger; chain_first_day/chain_last_day derive UTC day from matched on-chain checkout block.',
        'nft_contract': 'NFT contract 0xf8646a3ca093e97bb404c3b25e675c0394dd5b30 reused from existing Lucky evidence; Fair API serves tokenId only.',
    }
    out.executemany('INSERT OR REPLACE INTO coverage_notes VALUES (?,?)', list(notes.items()))
    out.commit()
    summary = dict(
        mode='rebuild' if rebuild else 'incremental',
        new_sets=total_sets, new_slots=total_slots, merkle_ok=merkle_ok, merkle_bad=merkle_bad,
        sets_total=out.execute('SELECT count(*) FROM sets').fetchone()[0],
        slots_total=out.execute('SELECT count(*) FROM slots').fetchone()[0],
        printings_total=out.execute('SELECT count(*) FROM printings').fetchone()[0],
        witness_slots=out.execute('SELECT count(*) FROM slots WHERE checkout_id IS NOT NULL').fetchone()[0],
        chain_matched_slots=out.execute('SELECT count(*) FROM slots WHERE chain_matched=1').fetchone()[0],
        elapsed_seconds=round(time.time() - t0, 3),
        preserved_before=existing_meta if not rebuild else None,
    )
    print(json.dumps(summary, indent=1))
    if args.metrics_out:
        Path(args.metrics_out).write_text(json.dumps(summary, indent=1))
    out.close()
    if chain_db: chain_db.close()

if __name__ == '__main__':
    main()
