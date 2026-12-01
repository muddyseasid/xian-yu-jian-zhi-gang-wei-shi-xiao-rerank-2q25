from copy import deepcopy

import pytest

from shiftfirst.cash_settlement.decision import basis
from shiftfirst.cash_settlement.service import materialize, run
from shiftfirst.runtime import instant

ROWS = [
    {'id': 'settle-kitchen', 'job': 'kitchen', 'amount': 80,
     'available': '2026-12-01T19:00:00.000000+00:00', 'batch': 'clr-1201'},
    {'id': 'settle-van-late', 'job': 'van-pack', 'amount': 108,
     'available': '2026-12-06T18:00:00.000000+00:00', 'batch': 'clr-1206'},
    {'id': 'settle-dock-late', 'job': 'dock-load', 'amount': 96,
     'available': '2026-12-05T18:00:00.000000+00:00', 'batch': 'clr-1205'},
]
JOBS = {
    'dock-load': {'id': 'dock-load', 'county': 'lake', 'district': 'north-lake',
                  'employer': 'pierworks', 'sector': 'logistics', 'pay': 27,
                  'posted': '2026-12-01T07:50:00.000000+00:00',
                  'start': '2026-12-01T13:00:00.000000+00:00',
                  'finish': '2026-12-01T17:00:00.000000+00:00', 'openings': 2},
    'kitchen': {'id': 'kitchen', 'county': 'lake', 'district': 'north-lake',
                'employer': 'pot-street', 'sector': 'catering', 'pay': 20,
                'posted': '2026-12-01T07:50:00.000000+00:00',
                'start': '2026-12-01T13:15:00.000000+00:00',
                'finish': '2026-12-01T17:15:00.000000+00:00', 'openings': 4},
    'van-pack': {'id': 'van-pack', 'county': 'lake', 'district': 'north-lake',
                 'employer': 'pierworks', 'sector': 'logistics', 'pay': 25,
                 'posted': '2026-12-01T07:50:00.000000+00:00',
                 'start': '2026-12-01T13:20:00.000000+00:00',
                 'finish': '2026-12-01T17:30:00.000000+00:00', 'openings': 3},
}
UPSTREAM = {
    'shift_board': {'items': ['van-pack', 'kitchen'],
                    'reasons': {'dock-load': 'exposure_cap'},
                    'terminal': 'lake-work', 'cards': [], 'sectors': {}, 'capacity': 6},
    'employer_balance': {'items': ['van-pack', 'kitchen'],
                         'reasons': {'dock-load': 'exposure_cap'},
                         'scores': {'van-pack': 2.3, 'kitchen': 1.7, 'dock-load': 2.0},
                         'jobs': JOBS, 'county': 'lake'},
}
QUERY = {'county': 'lake', 'person': 'w18',
         'available_from': '2026-12-01T09:00:00Z',
         'available_until': '2026-12-01T19:00:00Z',
         'limit': 2, 'at': '2026-12-01T08:00:00Z',
         'cash_goal': 150, 'need_by': '2026-12-02T00:00:00Z'}
AT = instant(QUERY['at'])


def decide(rows=ROWS, request=QUERY, upstream=UPSTREAM):
    return run(deepcopy(rows), deepcopy(request), deepcopy(upstream), AT)


def test_shortfall_uses_only_settlements_available_by_the_money_date():
    decision = decide()
    assert decision['cash']['status'] == 'shortfall'
    assert decision['cash']['on_time_net'] == 80
    assert decision['cash']['late_net'] == 204
    assert decision['cash']['shortfall'] == 70


def test_late_shifts_do_not_cover_the_shortfall():
    rows = [*ROWS, {'id': 'settle-kitchen-late', 'job': 'kitchen', 'amount': 12,
                    'available': '2026-12-05T18:00:00.000000+00:00', 'batch': 'clr-1205'}]
    settled, ignored = basis(rows)
    assert settled['kitchen']['amount'] == 80
    assert ignored[0]['reason'] == 'secondary_settlement_basis'
    decision = decide(rows)
    assert decision['cash']['on_time_net'] == 80
    assert decision['cash']['shortfall'] == 70


def test_retried_batch_is_only_payable_once():
    rows = [*ROWS, dict(ROWS[0], id='settle-kitchen-retry'),
            *ROWS[1:]]
    settled, ignored = basis(rows)
    assert settled['kitchen']['amount'] == 80
    reasons = {item['record']: item['reason'] for item in ignored}
    assert reasons['settle-kitchen-retry'] == 'retried_settlement_batch'
    decision = decide(rows)
    assert decision['cash']['on_time_net'] == 80
    assert [card['job'] for card in decision['redeemable']].count('kitchen') == 1


def test_one_basis_per_shift_even_with_several_batches():
    rows = [*ROWS, {'id': 'settle-kitchen-extra', 'job': 'kitchen', 'amount': 80,
                    'available': '2026-12-01T19:00:00.000000+00:00', 'batch': 'clr-1203'}]
    settled, ignored = basis(rows)
    assert settled['kitchen']['amount'] == 80
    assert [item['job'] for item in ignored] == ['kitchen']
    assert ignored[0]['reason'] == 'secondary_settlement_basis'
    decision = decide(rows)
    assert decision['cash']['on_time_net'] == 80
    assert [card['job'] for card in decision['redeemable']].count('kitchen') == 1


def test_spare_first_screen_slots_are_reserved_for_late_pay_only_while_short():
    decision = decide()
    assert decision['items'] == ['van-pack', 'kitchen', 'dock-load']
    assert decision['cash']['reserved'] == ['dock-load']
    assert decision['cards'][-1]['source'] == 'late_reserve'
    assert decision['cash']['remaining'] == 3
    met = decide(request=dict(QUERY, cash_goal=80))
    assert met['cash']['status'] == 'met'
    assert met['cash']['reserved'] == []
    assert met['items'] == ['van-pack', 'kitchen']


def test_redeemable_entries_reconcile_with_the_issued_cards():
    decision = decide()
    cards = {entry['job']: entry for entry in decision['cards']}
    for entry in decision['redeemable']:
        assert cards[entry['job']]['payout'] == entry['payout']
        assert cards[entry['job']]['basis'] == entry['basis']
    assert {entry['job'] for entry in decision['redeemable']} == {
        'van-pack', 'kitchen', 'dock-load'}


def test_absence_of_a_goal_keeps_the_first_screen_untouched():
    query = {key: value for key, value in QUERY.items() if key not in {'cash_goal', 'need_by'}}
    decision = decide(request=query)
    assert decision == UPSTREAM['shift_board']


def test_need_by_is_required_with_a_goal():
    query = {key: value for key, value in QUERY.items() if key != 'need_by'}
    with pytest.raises(ValueError, match='need_by'):
        decide(request=query)


def test_settlement_rows_quarantine_bad_values():
    accepted, rejected = materialize([], [dict(ROWS[0], amount=None), *ROWS[1:]], allow_remove=False)
    assert [row['id'] for row in accepted] == ['settle-dock-late', 'settle-van-late']
    assert rejected[0]['row'] == 1
    assert rejected[0]['reason'].startswith('amount:')


def test_settlement_window_is_half_open():
    effective, _ = materialize([], [dict(row, ends=QUERY['at']) for row in ROWS], allow_remove=False)
    assert run(effective, QUERY, UPSTREAM, AT) == run([], QUERY, UPSTREAM, AT)


def test_declined_shift_is_never_reissued_as_a_late_reserve():
    upstream = deepcopy(UPSTREAM)
    upstream['employer_balance']['reasons']['dock-load'] = 'declined_by_worker'
    decision = decide(upstream=upstream)
    assert decision['cash']['reserved'] == []
    assert 'dock-load' not in decision['items']


def test_first_screen_shift_without_settlement_is_marked_unfunded():
    decision = decide(rows=[ROWS[0]])
    assert decision['cash']['unfunded'] == ['van-pack']
    assert 'van-pack' not in {entry['job'] for entry in decision['redeemable']}
    card = next(entry for entry in decision['cards'] if entry['job'] == 'van-pack')
    assert card['payout'] is None and card['basis'] is None


def test_money_date_must_not_precede_the_observation_time():
    with pytest.raises(ValueError, match='need_by'):
        decide(request=dict(QUERY, need_by='2026-12-01T07:00:00Z'))
