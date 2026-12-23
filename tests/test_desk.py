"""End-to-end inputs → audits → boards. None of the fixtures can be used in production."""

import json
from copy import deepcopy

import pytest

from engine import publish, records
from tests.desk_fixture import (
    CUT,
    DAY,
    A,
    H,
    approve,
    prep,
    put,
    quote,
    reading,
    review,
    source,
    statement,
    thesis,
    world,
)
from tests.test_records import write


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(records, 'today', lambda: DAY)
    return world(tmp_path)


def run(root, *options):
    return publish.main(['--data-dir', str(root), *options])


def get(root, name='research'):
    return records.read(root / 'public' / f'{name}.json')


def boards(root):
    assert run(root) == 0
    doc = get(root)
    return [r['ticker'] for r in doc['safety']], [r['ticker'] for r in doc['watch']]


def test_only_one_route_independent_ah_exact_boundary_and_reprice(root):
    prep(root, (2025,))
    report = approve(root)
    assert boards(root) == ([A, H], [])  # weak moat, exactly .70 including FX
    a, h = get(root)['safety']
    assert a['total_shares'] == h['total_shares'] == 100
    assert a['routes'][0]['low'] == 10 and h['routes'][0]['low'] == 12.5
    assert a['routes'][0]['margin'] == 0.30 and h['routes'][0]['revisit'] == 8.75
    quote(root, H, 8.750001)
    assert boards(root) == ([A], [H])
    quote(root, A, 7.000001)
    assert boards(root) == ([], [A, H])
    assert records.read(root / 'reports/graham.json') == report
    assert not get(root, 'buffett')['rows']


def test_buffett_alone_no_factor_needed_and_two_theses_never_blended(root):
    prep(root, operating_ebit=5)
    b = approve(root, 'BUFFETT')
    assert boards(root) == ([A, H], [])
    assert not get(root, 'buffett')['rows']
    assert get(root)['safety'][0]['routes'][0]['price_test']
    g = approve(root)
    assert boards(root) == ([A, H], [])
    rows = get(root)['safety'][0]['routes']
    assert len(rows) == 2 and rows[0]['high'] != rows[1]['high']
    put(root, 'review', review(root, g, 'DISPUTED', 'skeptic'))
    assert boards(root) == ([A, H], [])
    assert [r['route'] for r in get(root)['safety'][0]['routes']] == ['BUFFETT']
    put(root, 'review', review(root, b, 'DISPUTED', 'skeptic'))
    assert boards(root) == ([], [])
    assert len(get(root, 'companies/alpha')['dossier']['history']) == 2


def test_first_in_factors_never_promotes_and_releases_are_removed(root):
    prep(root, operating_wc_change=-90)
    assert boards(root) == ([], [])
    g = get(root, 'graham')['rows'][0]
    assert (
        g['ncav'] == 1100
        and g['multiple'] == pytest.approx(7 / 11)
        and g['below_two_thirds']
        and g['below_one']
    )
    b = get(root, 'buffett')['rows'][0]
    assert b['median_roic'] == 0.15 and b['cash_conversion'] == 1.4 and b['leverage'] == 0.1
    assert b['normalized_fcff'] == 130 and b['ev'] == 800 and b['fcff_yield'] == pytest.approx(130 / 800)
    assert '营运资金' in ''.join(b['risks'])
    assert get(root, 'buffett')['rows'][1]['ev'] == 800  # HK price divided by FX
    quote(root, H, 3)
    assert boards(root) == ([], [])
    assert [x['ticker'] for x in get(root, 'graham')['rows']] == [H, A]
    assert [x['ticker'] for x in get(root, 'buffett')['rows']] == [H, A]


@pytest.mark.parametrize(
    'changes',
    [{'total_shares': None}, {'total_shares': 5}, {'fx': None}, {'trading_status': 'SUSPENDED'}],
)
def test_unreliable_market_data_do_not_cross(root, changes):
    prep(root)
    approve(root)
    if changes.get('total_shares', '') is None:
        quote(root, A, 1, total_shares=None)
    quote(root, H, 1, **changes)
    assert H not in boards(root)[0]
    assert all(r['ticker'] != H for r in get(root, 'graham')['rows'])
    assert any(r['ticker'] == H and r['reasons'] for r in get(root, 'buffett')['excluded'])


def test_missing_original_or_tampering_breaks_chain(root):
    prep(root)
    r = thesis(root)
    wrong = deepcopy(r)
    wrong['calculation']['low'] = '9000000000'
    with pytest.raises(ValueError):
        put(root, 'report', wrong)
    put(root, 'report', r)
    for bad in ('self', 'amount', 'counter', 'locator', 'calculation'):
        v = review(root, r)
        if bad == 'self':
            v['reviewer_agent'] = r['author_agent']
        if bad == 'amount':
            v['checked_amounts']['st-2025']['current_assets'] *= 10000
        if bad == 'counter':
            del v['checks']['counter']
        if bad == 'locator':
            v['checked_sources'][0]['locator'] = '另一附注第 1 页'
        if bad == 'calculation':
            v['recalculation']['low'] = '1'
        with pytest.raises(ValueError):
            put(root, 'review', v)
    put(root, 'review', review(root, r))
    assert boards(root)[0]
    (root / 'sources' / (r['evidence'][0]['sha256'] + '.pdf')).unlink()
    assert records.main(['--data-dir', str(root), 'check']) == 1
    assert run(root, '--check') == 1
    assert run(root) == 1


def test_suspension_is_not_a_promotion(root, monkeypatch):
    prep(root)
    approve(root)
    quote(root, A, 1)
    assert boards(root)[0]
    put(
        root,
        'event',
        {
            'event_id': 'ev-1',
            'agent': 'archivist',
            'kind': 'MATERIAL',
            'ticker': None,
            'source': source(root, 'sale', '2026-12-05', '2026-12-05'),
            'detail': '核心业务已公告出售给关联方。',
        },
    )
    assert boards(root) == ([], [])
    monkeypatch.setattr(records, 'today', lambda: '2027-01-10')
    assert boards(root) == ([], []) and get(root)['status'] == 'STALE'


def test_old_tags_and_missing_sources_do_not_move_checkpoint_and_replay(root):
    from tests.test_scans import _scan_round

    put(root, 'scan_round', _scan_round())
    row = reading(root, 'NEEDS_SOURCE')
    put(root, 'reading', row)
    put(root, 'reading', row)
    assert boards(root) == ([], [])
    ledger = get(root, 'ledger')
    assert ledger['total'] == 2 and ledger['read_count'] == 0 and ledger['next_issuer_id'] == 'alpha'
    assert ledger['follow_up'][0]['issuer_id'] == 'alpha'
    fixed = {**reading(root, 'SKIP'), 'parent_reading_id': 'rd-01', 'reading_id': 'rd-02'}
    for field, wrong in [
        ('package_id', 'p-0002'),
        ('roster_version', '0' * 64),
        ('decision_as_of', '2026-11-30'),
    ]:
        with pytest.raises(ValueError):
            put(root, 'reading', {**fixed, field: wrong})
    late = deepcopy(fixed)
    late['source']['disclosed_on'] = '2026-12-02'
    with pytest.raises(ValueError):
        put(root, 'reading', late)
    put(root, 'reading', fixed)
    put(root, 'reading', fixed)
    assert boards(root) == ([], [])
    ledger = get(root, 'ledger')
    assert ledger['read_count'] == 1 and ledger['next_issuer_id'] == 'beta' and not ledger['follow_up']
    assert ledger['packages'][0]['next_issuer_id'] == 'beta'
    before = {p: p.read_bytes() for p in root.rglob('*.json')}
    assert run(root, '--check') == run(root) == 0
    assert before == {p: p.read_bytes() for p in root.rglob('*.json')}


def test_identity_overlay_joins_by_registered_id_and_splits_false_friends(root):
    """Do not change old scans, frozen packages or FX files to 'fix' an outdated map."""
    from engine import identity
    from engine import reading as book
    from engine.sync_universe import _resolved_issuer_map

    assert not _resolved_issuer_map(
        {A: {'market': 'A_SHARE', 'name': '同名'}, H: {'market': 'HK_CONNECT', 'name': '同名'}}, {}
    )
    first = book.freeze(root, CUT)
    # Same name, DIFFERENT registered issuers. Rehome H without borrowing alpha's financials.
    s = records.load(root)
    a = {'code': '000001', 'orgId': 'id1', 'zwjc': '同名', 'category': 'A股'}
    h = {'code': '00001', 'orgId': 'id2', 'zwjc': '同名', 'category': '港股'}
    b = next(sec for sec in s.securities.values() if sec['issuer_id'] == 'beta')
    regs = {'a': {'stockList': [a]}, 'h': {'stockList': [h]}}
    regs['a' if b['market'] == 'A_SHARE' else 'h']['stockList'].append(
        {
            'code': b['ticker'].split('.')[0],
            'orgId': 'id3',
            'zwjc': '乙',
            'category': 'A股' if b['market'] == 'A_SHARE' else '港股',
        }
    )
    files = {}
    for kind, row in regs.items():
        files[kind] = root / f'{kind}.json'
        write(files[kind], row)
    identity.install(root, DAY, files, {})
    s = records.load(root)
    assert s.securities[H]['issuer_id'] == '00001-hk' and '00001-hk' not in s.financials
    assert 'fx' not in s.prices[H] and records.read(root / 'prices' / H / '2026-12-22.json')['fx']
    assert run(root) == 0 and get(root, 'ledger')['total'] == 3
    assert first['roster_version'] in s.rosters
    new = book.freeze(root, DAY)
    assert new['roster_version'] != first['roster_version']
    # Re-evaluated with a later disclosure register, never inferred from the local share fields.
    h.update(orgId='id1', zwjc='另一个简称')
    write(files['h'], regs['h'])
    with pytest.raises(FileExistsError):
        identity.install(root, DAY, files, {})
    with pytest.raises(ValueError):
        identity.install(root, '2027-01-01', files, {})
    next(iter((root / 'identity' / 'originals').glob('*.json'))).write_bytes(b'{}')
    with pytest.raises(ValueError, match='SHA-256'):
        records.load(root)


def test_irregular_or_zero_volume_is_not_trading():
    from engine.sync_universe import parse_tencent_quote

    fields = [''] * 80
    fields[3], fields[45], fields[30], fields[73] = '7.3', '100', '20261223150500', '123456'
    for volume, status in [('', 'UNKNOWN'), ('0', 'UNKNOWN'), ('25', 'TRADING')]:
        fields[6] = volume
        assert parse_tencent_quote(A, '~'.join(fields))['trading_status'] == status


def test_same_pdf_can_cover_statement_and_a_different_business_note(root):
    d = reading(root)
    d['source'].update(id='product', locator='第 20 页设备寿命与更换周期')
    put(root, 'reading', d)
    doc = statement(root)
    put(root, 'statement', doc)
    report = thesis(root, extra={'evidence': [doc['source'], d['source']]})
    put(root, 'report', report)
    # Even a second ID cannot turn one disclosure into independent corroboration.
    bad = deepcopy(report)
    bad['evidence'][1]['issuer_id'] = 'beta'
    bad['evidence'][1]['attribution'] = 'COUNTERPARTY'
    with pytest.raises(ValueError):
        records.calculate(records.load(root), bad)


def test_new_filing_expiry_and_missing_reading_are_distinct_from_empty_lists(root, capsys):
    prep(root)
    approve(root)
    assert run(root) == 0
    v = dict(statement(root), available_on='2026-12-03')
    put(root, 'statement', {**v, 'statement_id': 'restated'})
    assert boards(root) == ([], [])
    assert '新财报' in str(get(root)['paused'])
    sha = source(root, 'read-extra')['sha256']
    row = reading(root, 'SKIP')
    row.update(source=source(root, 'read-extra'), parent_reading_id='rd-01', reading_id='rd-02')
    put(root, 'reading', row)
    (root / 'sources' / f'{sha}.pdf').unlink()
    capsys.readouterr()
    assert run(root, '--web-status') == 1
    diag = json.loads(capsys.readouterr().out)
    assert diag['status'] == 'FAILED' and diag['missing'][0]['sha256'] == sha
    assert diag['checkpoint']['read_count'] == 0


def test_even_small_total_share_disagreement_or_fx_expiry_stops_a_close_call(root):
    prep(root)
    approve(root)
    quote(root, A, 0.7, total_shares=1000, listing_shares=950)
    quote(root, H, 0.8, total_shares=1001, listing_shares=51)
    assert boards(root) == ([], [])
    quote(
        root,
        H,
        0.8,
        total_shares=1000,
        listing_shares=50,
        fx={'from_currency': 'CNY', 'fx_rate': 1.25, 'fx_date': '2026-12-10', 'fx_source': 'test'},
    )
    assert boards(root) == ([A], [])
    assert '汇率过期' in str(get(root)['paused'])


def test_exact_ncav_threshold_inputs_and_exclusion_categories(root):
    prep(root, current_assets=1550, operating_wc_change=-20)
    assert boards(root) == ([], [])
    g, b = get(root, 'graham'), get(root, 'buffett')
    assert not g['rows'][0]['below_two_thirds']
    assert g['rows'][0]['current_assets'] == 1550 and g['rows'][0]['total_liabilities'] == 400
    assert b['rows'][0]['series'][0]['operating_wc_change'] == -20
    assert b['rows'][0]['interest_debt'] == 100
    quote(root, A, 10.50)
    quote(root, H, 6, trading_status='UNKNOWN')
    assert boards(root) == ([], [])
    g = get(root, 'graham')
    assert not g['rows'][0]['below_one']
    assert any(o['ticker'] == H and o['category'] == 'PAUSED' for o in g['excluded'])
    assert get(root, 'ledger')['next_name']


def test_no_ev_proxy_and_no_year_splicing(root):
    prep(root, operating_ebit=20)
    new = statement(root, operating_ebit=20)
    new.update(statement_id='st-restated', available_on='2026-11-20')
    for name in ('values', 'locators'):
        del new[name]['excess_cash']
    put(root, 'statement', new)
    assert boards(root) == ([], [])
    reasons = next(v['reasons'] for v in get(root, 'buffett')['excluded'] if v['ticker'] == A)
    assert 'ROIC' in str(reasons) and '可用超额现金' in str(reasons)


def test_batch_validates_all_and_does_not_credit_a_fake_original(root):
    good = reading(root)
    bad = {**good, 'reading_id': 'rd-02', 'parent_reading_id': 'rd-01', 'package_id': 'p-0003'}
    with pytest.raises(ValueError):
        records.submit_batch(root, 'reading', [good, bad], 'reader')
    assert not records.load(root).readings
    from hashlib import sha256

    spoof = b'<html>no PDF</html>'
    key = sha256(spoof).hexdigest()
    (root / 'sources' / f'{key}.pdf').write_bytes(spoof)
    good['source']['sha256'] = key
    with pytest.raises(ValueError):
        put(root, 'reading', good)


def test_unreviewed_revision_never_resurrects_superseded_route(root):
    prep(root)
    approve(root)
    assert boards(root) == ([A, H], [])
    revised = thesis(root, rid='revision', parent='graham')
    put(root, 'report', revised)
    assert boards(root) == ([], [])
    assert '尚未独立复核' in str(get(root)['paused'])
    assert len(get(root, 'companies/alpha')['dossier']['history']) == 2


def test_partial_list_cannot_be_substituted_for_frozen_scope(root):
    from engine import reading as book

    # Even a correctly digested subset is not a full fixed directory.
    sub = book.roster(['alpha'], CUT)
    write(root / 'rosters' / f"{sub['roster_version']}.json", sub)
    assert records.main(['--data-dir', str(root), 'check']) == 1
    assert run(root, '--check') == 1


def test_frozen_replay_uses_the_right_issuer_map_and_does_not_erase_a_hole(root):
    from engine import reading as book

    prior = book.freeze(root, CUT)
    src = source(root, 'betafy')
    src['issuer_id'] = 'beta'
    second = dict(
        reading(root, 'SKIP'),
        issuer_id='beta',
        source=src,
        reading_id='rd-b',
        fact='乙银行今年对两家钢厂发放的是有追索权的保理贷款。',
    )
    assert records.submit_batch(root, 'reading', [second, second], 'reader') == [
        root / 'readings' / 'rd-b.json'
    ]
    assert book.plan(records.load(root))['next_issuer_id'] == 'alpha'
    put(root, 'reading', reading(root))
    newer = book.freeze(root, DAY)
    changed = dict(
        reading(root, 'NEEDS_SOURCE'),
        reading_id='rd-02',
        parent_reading_id='rd-01',
        roster_version=newer['roster_version'],
        decision_as_of=DAY,
        read_on=DAY,
    )
    put(root, 'reading', changed)
    s = records.load(root)
    old = book.plan(s, frozen_version=prior['roster_version'])
    assert old['read_count'] == 2 and old['next_issuer_id'] is None
    assert book.plan(s)['next_issuer_id'] == 'alpha'
    # Explicitly naming the current version must yield the same result as resuming it.
    assert book.plan(s, frozen_version=newer['roster_version']) == book.plan(s)


def test_annual_comparative_never_leaks_back_or_fills_new_version_from_old(root):
    from engine import reading as book

    v = statement(root, 2023)
    v24 = statement(root, 2024)
    comparison = dict(
        v,
        statement_id='fy23-revision',
        available_on='2025-04-20',
        source=dict(
            v24['source'],
            period_end='2023-12-31',
            id='fy23-restated',
            locator='第 23 页，同一控制并购后的上年比较数',
        ),
        values={'ocf': 111},
        locators={'ocf': '第 25 页现金流量表的重列上年数'},
    )
    for _ in range(2):
        assert len(records.submit_batch(root, 'statement', [v, comparison, v24], 'archivist')) == 3
    s = records.load(root)
    assert len(s.statements) == 3
    assert book.annual(s.statements.values(), '2025-04-19') == [v]
    assert book.annual(s.statements.values(), '2025-04-20') == [comparison, v24]


def test_listing_cannot_pose_as_the_total_even_if_the_quotes_agree(root):
    prep(root)
    approve(root)
    quote(root, A, 5, total_shares=95, listing_shares=95)
    quote(root, H, 5, total_shares=95, listing_shares=5)
    assert boards(root) == ([], [])
    assert '总股本口径冲突' in str(get(root)['paused'])
    assert not get(root, 'graham')['rows'] and not get(root, 'buffett')['rows']


def test_detected_share_change_and_unaddressed_notice_require_new_work(root):
    prep(root)
    approve(root)
    quote(root, A, 3, day=DAY, total_shares=200)
    quote(root, H, 3, day=DAY, total_shares=200)
    assert boards(root) == ([], [])
    assert '股本变化' in str(get(root)['paused'])


def test_suspension_notice_overrides_volume_until_fresh_resumption_quote(root):
    prep(root)
    approve(root)

    def notice(k, day):
        put(
            root,
            'event',
            {
                'event_id': k.lower(),
                'agent': 'archivist',
                'kind': k,
                'ticker': H,
                'source': source(root, k.lower(), day, day),
                'detail': '港股交易状态正式公告。',
            },
        )

    notice('SUSPENSION', '2026-12-21')
    assert boards(root) == ([A], [])
    assert '停牌' in str(get(root)['paused'])
    notice('RESUMPTION', DAY)
    assert boards(root) == ([A], [])
    quote(root, H, 6, day=DAY)
    assert boards(root) == ([A, H], [])


def test_after_new_interim_no_cutoff_only_resubmission(root):
    prep(root)
    approve(root)
    interim = source(root, 'interim', '2026-12-02', '2026-09-30')
    put(
        root,
        'event',
        {
            'event_id': 'interim',
            'agent': 'archivist',
            'kind': 'FILING',
            'ticker': None,
            'source': interim,
            'detail': '披露新一期中期财报，需复核存量检修合同。',
        },
    )
    assert boards(root) == ([], [])
    approve(root, rid='cut-only', parent='graham', extra={'decision_as_of': '2026-12-02'})
    assert boards(root) == ([], [])
    reviewed = thesis(
        root,
        rid='addressed',
        parent='cut-only',
        extra={'decision_as_of': '2026-12-02', 'evidence': [statement(root)['source'], interim]},
    )
    reviewed['argument']['counter']['evidence_ids'].append('interim')
    put(root, 'report', reviewed)
    put(root, 'review', review(root, reviewed))
    assert boards(root) == ([A, H], [])


def test_senior_claims_cannot_ignore_an_explicit_minority_even_without_preferred(root):
    v = statement(root, minority_interest=180)
    for k in ('values', 'locators'):
        del v[k]['preferred_equity']
    with pytest.raises(ValueError, match='优先索偿'):
        put(root, 'statement', v)


def test_currency_units_risks_and_real_financial_coverage(root):
    from engine import reading as book

    put(root, 'reading', reading(root))
    for year in (2023, 2024, 2025):
        doc = statement(root, year, operating_wc_change=-11)
        doc['source']['unit'] = 'THOUSAND'
        doc.update(risk_notes=['保函资金不一定能自由使用。'], cycle_peak=True)
        v = book.amounts(doc)
        assert v['ocf'] == 140000 and v['tax_rate'] == 0.25 and v['diluted_shares'] == 100
        put(root, 'statement', doc)
    assert boards(root) == ([], [])
    g, b = get(root, 'graham'), get(root, 'buffett')
    assert g['rows'][0]['ncav'] == 1100000 and '保函资金' in str(g['rows'][0]['risks'])
    assert b['rows'][0]['normalized_fcff'] == 130000 and b['rows'][0]['ev'] == 100700
    assert '可能处于周期高点' in b['rows'][0]['risks'] and '释放' in str(b['rows'][0]['risks'])
    assert g['coverage']['complete_issuers'] == b['coverage']['complete_issuers'] == 1
    assert g['coverage']['securities'] == len(g['rows']) + len(g['excluded']) == 3


def test_expiry_even_when_the_new_price_is_much_lower(root, monkeypatch):
    prep(root)
    approve(root)
    monkeypatch.setattr(records, 'today', lambda: '2027-03-02')
    for ticker in (A, H):
        quote(root, ticker, 0.15, day='2027-03-02')
    assert boards(root) == ([], [])
    assert '研究到期' in str(get(root)['paused'])


def test_no_legacy_sample_or_rewrites_against_a_frozen_directory(root, monkeypatch):
    from engine import sync_universe as sync

    reading(root)
    monkeypatch.setattr(sync, 'DATA_DIR', root)
    monkeypatch.setattr(
        sync, 'refresh_total_shares_snapshot', lambda *a, **kw: pytest.fail('不可覆盖历史股本')
    )
    monkeypatch.setattr(sync, 'fetch_universe_a', lambda *a, **kw: pytest.fail('不可更换冻结名册'))
    for args in (['--refresh-shares'], []):
        with pytest.raises(SystemExit):
            sync.main(args)


def test_ah_fx_gap_refresh_is_not_an_assignment_and_never_edits_the_old_quote(root, monkeypatch):
    from engine import reading as book
    from engine import sync_universe as sync

    quote(root, H, 8.75, fx=None)
    old = (root / 'prices' / H / '2026-12-22.json').read_bytes()
    book.freeze(root, CUT)

    def get_quotes(tickers, refresh):
        assert tickers == sorted((A, H)) and refresh
        return {
            t: {
                'price': 8,
                'price_date': DAY,
                'shares_outstanding': 100,
                'source': 'test',
                'total_shares': 100,
                'trading_status': 'TRADING',
            }
            for t in tickers
        }

    def fx(base, quote, refresh):
        assert (base, quote) == ('CNY', 'HKD') and refresh
        return {'rate': 1.25, 'date': '2026-12-22', 'source': 'test'}

    monkeypatch.setattr(sync, 'fetch_quotes', get_quotes)
    monkeypatch.setattr(sync, 'fetch_fx', fx)
    assert sync.append_quotes(root, missing_fx=True) == 0
    assert sync.append_quotes(root, missing_fx=True) == 0
    s = records.load(root)
    assert s.prices[H]['fx']['fx_rate'] == 1.25 and s.prices[A]['price_date'] == DAY
    assert (root / 'prices' / H / '2026-12-22.json').read_bytes() == old
    assert not s.readings and book.plan(s)['next_issuer_id'] == 'alpha'


def test_archive_local_hash_recovery_deduplicates_and_never_patches_evidence(root):
    from engine import archive

    prep(root)
    approve(root)
    refs = archive.inventory(root)
    assert len(refs) == 3 and not archive.gaps(root)
    assert any(len(d['references']) == 3 for d in refs)
    before = {p: p.read_bytes() for p in root.glob('*/*.json')}
    offline = root / 'staging'
    offline.mkdir()
    for doc in refs:
        path = root / 'sources' / f"{doc['sha256']}.pdf"
        path.rename(offline / path.name)
    assert len(archive.gaps(root)) == 3
    corrupt = offline / f"{refs[-1]['sha256']}.pdf"
    good = corrupt.read_bytes()
    corrupt.write_bytes(good + b' changed')
    with pytest.raises(ValueError):
        archive.restore(root, [offline])
    assert len(archive.gaps(root)) == 3
    corrupt.write_bytes(good)
    assert archive.restore(root, [offline]) == 3
    assert archive.restore(root, [offline]) == 0
    assert records.load(root).route_reports and not archive.gaps(root)
    assert all(p.read_bytes() == content for p, content in before.items())
    with pytest.raises(ValueError):
        archive.deposit(root, corrupt, '0' * 64)


def test_release_checks_every_byte_and_cannot_publish_a_stray_profile(root, capsys):
    assert run(root) == 0
    capsys.readouterr()
    published = root / 'public' / 'research.json'
    original = published.read_bytes()
    for file in [published, root / 'public' / 'companies' / 'stray.json']:
        file.write_bytes(b'[]')
        assert run(root, '--web-status') == 1
        assert json.loads(capsys.readouterr().out)['status'] == 'FAILED'
        assert file.read_bytes() == b'[]'
        assert run(root) == 0
        capsys.readouterr()
        assert published.read_bytes() == original
    assert run(root, '--web-status') == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'READY'


def test_value_too_sensitive_cannot_publish_a_spurious_range(root):
    prep(root)
    bad = thesis(root)
    bad['assumptions']['low']['payout_rate'] = 0.25
    with pytest.raises(ValueError, match='敏感'):
        records.calculate(records.load(root), bad)
    bad.update(conclusion='INSUFFICIENT_EVIDENCE', reliability='SENSITIVE')
    with pytest.raises(ValueError, match='敏感'):
        records.calculate(records.load(root), bad)
    bad.update(assumptions=None, calculation=None, statement_ids=[])
    put(root, 'report', bad)
    put(root, 'review', review(root, bad))
    assert boards(root) == ([], [])
    assert '估不准' in str(get(root)['paused'])


def test_one_hundred_plus_issuers_no_overlap_or_local_security_double_count(root):
    from engine import reading as book

    base = records.read(root / 'issuers' / 'alpha.json')
    for i in range(99):
        key = f'issuer-{i:03d}'
        write(root / 'issuers' / f'{key}.json', dict(base, issuer_id=key))
        ticker = f'{i + 100:06d}.SZ'
        write(
            root / 'securities' / f'{ticker}.json',
            dict(records.read(root / 'securities' / f'{A}.json'), issuer_id=key, ticker=ticker),
        )
    frozen = book.freeze(root, CUT)
    s = records.load(root)
    all_packets = book.plan(s)['packages']
    assert [p['count'] for p in all_packets] == [50, 50, 1]
    assert [i for p in all_packets for i in p['issuer_ids']] == frozen['issuer_ids']
    packet = book.plan(s, selected='p-0001')['packages'][0]
    assert packet['members'][0]['tickers'] == [H, A] or packet['members'][0]['tickers'] == [A, H]
    assert packet['members'][0]['issuer_id'] == 'alpha' and packet['members'][0]['status'] == 'UNREAD'


def test_one_original_may_support_several_locations_but_not_several_issuers(root):
    prep(root)
    first = records.load(root).readings['rd-01']
    other = dict(
        first,
        reading_id='rd-beta',
        issuer_id='beta',
        fact='乙公司的银行保理业务有部分采用追索权安排，与无追索权转让不同。',
        source=dict(first['source'], id='other-bank', issuer_id='beta', publisher='乙公司'),
    )
    with pytest.raises(ValueError, match='原件'):
        put(root, 'reading', other)
    # A revised disclosure needs its own bytes. One URL cannot name both.
    next_doc = statement(root, 2025)
    next_doc.update(statement_id='restated', available_on='2026-11-01')
    next_doc['source']['sha256'] = source(root, 'different')['sha256']
    with pytest.raises(ValueError, match='原件'):
        put(root, 'statement', next_doc)
    assert len(records.load(root).readings) == 1


def test_a_quote_before_the_corporate_action_never_uses_a_new_share_count(root):
    prep(root)
    put(
        root,
        'event',
        {
            'event_id': 'split',
            'agent': 'archivist',
            'kind': 'SHARES_CHANGE',
            'ticker': None,
            'source': source(root, 'split', DAY, DAY),
            'detail': '今日普通股完成一拆二并开始交易。',
        },
    )
    quote(root, A, 3, day=DAY, total_shares=200, listing_shares=190)
    assert boards(root) == ([], [])
    for board in ('graham', 'buffett'):
        assert [row['ticker'] for row in get(root, board)['rows']] == [A]
        assert any(
            e['ticker'] == H and '股本变化' in str(e['reasons']) for e in get(root, board)['excluded']
        )


def test_only_a_dated_and_confirmed_share_notice_can_retire_an_old_master_total(root):
    p = root / 'issuers' / 'alpha.json'
    write(p, dict(records.read(p), total_shares=100))
    prep(root)
    approve(root)
    for ticker, price, listed in [(A, 3, 190), (H, 4, 10)]:
        quote(root, ticker, price, day=DAY, total_shares=200, listing_shares=listed)
    assert boards(root) == ([], [])
    assert not get(root, 'graham')['rows']
    notice = {
        'event_id': 'split',
        'agent': 'archivist',
        'kind': 'SHARES_CHANGE',
        'ticker': None,
        'total_shares': 200,
        'source': source(root, 'split', DAY, DAY),
        'detail': '今日普通股完成一拆二，总股本变为 200 股。',
    }
    with pytest.raises(ValueError):
        put(root, 'event', dict(notice, kind='MATERIAL'))
    with pytest.raises(ValueError):
        put(
            root,
            'event',
            dict(notice, source=dict(notice['source'], kind='IR', attribution='COMPANY_CLAIM')),
        )
    put(root, 'event', notice)
    # The market input is reconciled but research is still paused until re-evaluated and reviewed.
    assert boards(root) == ([], [])
    assert '股本变化' in str(get(root)['paused'])
    assert [row['total_shares'] for row in get(root, 'graham')['rows']] == [200, 200]
    assert records.read(p)['total_shares'] == 100
    quote(root, H, 4, day=DAY, total_shares=199, listing_shares=10)
    assert boards(root) == ([], [])
    assert not get(root, 'graham')['rows']


def test_unknown_restrictions_are_not_evidence_that_all_cash_is_available(root):
    s = statement(root)
    for field in ('values', 'locators'):
        s[field].pop('restricted_cash')
    put(root, 'statement', s)
    assert boards(root) == ([], [])
    assert '受限资金待核' in str(get(root, 'graham')['rows'][0]['risks'])


def test_web_receipt_covers_only_complete_public_files_and_previews_do_not_promote_leads(root, capsys):
    from hashlib import sha256

    prep(root)
    receipt = root / 'public' / 'release.json'
    assert run(root, '--check') == 0 and not receipt.exists()
    assert boards(root) == ([], [])
    research = get(root)
    preview = research['preview']
    assert preview['leads'] == get(root, 'ledger')['leads'][:3] and preview['leads']
    for method in ('graham', 'buffett'):
        board = get(root, method)
        assert preview[method]['rows'] == board['rows'][:4] and preview[method]['rows']
        assert preview[method]['complete_issuers'] == board['coverage']['complete_issuers']

    files = [root / 'index.json', *root.glob('companies/*.json'), *root.glob('public/**/*.json')]
    lines = [
        f'{records.digest(path)}  {path.relative_to(root).as_posix()}\n'
        for path in sorted(files) if path != receipt
    ]
    release = records.read(receipt)
    assert release['as_of'] == research['as_of'] == DAY
    assert release['status'] == research['status'] == 'READY'
    assert release['snapshot'] == {
        'version': 1, 'file_count': len(lines), 'sha256': sha256(''.join(lines).encode()).hexdigest(),
    }
    capsys.readouterr()
    assert run(root, '--web-status') == 0
    assert json.loads(capsys.readouterr().out) == release
    receipt.unlink()
    assert run(root, '--web-status') == 1
    assert json.loads(capsys.readouterr().out)['status'] == 'FAILED' and not receipt.exists()


def test_expired_prices_remain_suspended_in_a_complete_release(root, monkeypatch, capsys):
    prep(root)
    approve(root)
    assert run(root) == 0
    receipt = get(root, 'release')
    monkeypatch.setattr(records, 'today', lambda: '2026-12-31')
    capsys.readouterr()
    assert run(root, '--web-status') == 0
    diagnostic = json.loads(capsys.readouterr().out)
    assert diagnostic['status'] == 'STALE' and diagnostic['error']
    assert get(root, 'release') == receipt  # No relabelling the archived publication with today's date.
    assert boards(root) == ([], [])
    assert get(root, 'release')['status'] == 'STALE' and get(root, 'release')['error'] is None
    assert not get(root)['preview']['graham']['rows']
    assert get(root)['preview']['leads']
