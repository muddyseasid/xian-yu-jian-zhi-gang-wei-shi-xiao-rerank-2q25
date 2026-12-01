from ..runtime import instant
from ..semantics import number, outcome

EPSILON = 1e-9

FIRST_SCREEN = 'first_screen'
LATE_RESERVE = 'late_reserve'


def money(value):
    return round(value, 2)


def basis(rows):
    """Choose one confirmation basis per shift for the current period.

    Records of one settlement batch share a ``batch`` identifier. Within a
    batch only one record is kept, so retrying the same batch never adds
    payable amount. A shift that still carries several batches is confirmed
    by a single record — the earliest one — so its payout is never accumulated
    twice, and a later batch cannot replace an earlier on-time settlement and
    push the shift past the money date. Dropped records carry their reason.
    """
    batches = {}
    for row in rows:
        batches.setdefault((row['job'], row['batch']), []).append(row)
    ignored, keepers = [], {}
    for (job, _), members in batches.items():
        members.sort(key=lambda row: (row['available'], row['id']))
        keepers.setdefault(job, []).append(members[0])
        ignored += [{'record': row['id'], 'job': job, 'reason': 'retried_settlement_batch'}
                    for row in members[1:]]
    chosen = {}
    for job, candidates in keepers.items():
        candidates.sort(key=lambda row: (row['available'], row['id']))
        keep = candidates[0]
        chosen[job] = {'record': keep['id'], 'amount': keep['amount'],
                       'available': keep['available'], 'batch': keep['batch']}
        ignored += [{'record': row['id'], 'job': job, 'reason': 'secondary_settlement_basis'}
                    for row in candidates[1:]]
    return chosen, sorted(ignored, key=lambda item: (item['job'], item['record']))


def reserve(page, picked, settled, need_by, slots):
    """Leave the first screen's spare slots to late, well-paid shifts.

    Spare slots are only used while the cash goal stays short. They are
    filled by shifts that settle after the money date, highest payout first,
    because those shifts still have retention value even though they never
    reduce the shortfall. A shift the worker explicitly declined is never
    reissued.
    """
    late = [key for key in page['jobs']
            if key not in picked and key in settled
            and page['reasons'].get(key) != 'declined_by_worker'
            and settled[key]['available'] > need_by and settled[key]['amount'] > 0]
    late.sort(key=lambda key: (-settled[key]['amount'], key))
    return late[:max(0, slots)]


def card(page, job, settled, need_by, source):
    shift = page['jobs'][job]
    entry = {'job': job, 'source': source, 'sector': shift['sector'],
             'employer': shift['employer'], 'start': shift['start'],
             'finish': shift['finish'], 'hourly': shift['pay'],
             'payout': None, 'available': None, 'batch': None, 'basis': None,
             'on_time': None}
    if settled is not None:
        entry.update(payout=money(settled['amount']), available=settled['available'],
                     batch=settled['batch'], basis=settled['record'],
                     on_time=settled['available'] <= need_by)
    return entry


def redeem(entry):
    return {'job': entry['job'], 'source': entry['source'], 'payout': entry['payout'],
            'available': entry['available'], 'batch': entry['batch'],
            'basis': entry['basis'], 'on_time': entry['on_time']}


def reconcile(cards, redeemable):
    """Every redeemable basis must name the same shift's payout exactly once.

    A failed reconciliation is a validation error: the request is refused and
    no new receipt replaces the previously issued one.
    """
    by_job = {entry['job']: entry for entry in cards}
    seen = set()
    for entry in redeemable:
        if entry['job'] in seen or entry['job'] not in by_job:
            raise ValueError('settlement basis does not reconcile with the issued list')
        if by_job[entry['job']]['payout'] != entry['payout']:
            raise ValueError('settlement amount drifted from the issued card')
        seen.add(entry['job'])
    return redeemable


def evaluate(rows, request, upstream, at):
    board = upstream['shift_board']
    if request.get('cash_goal') is None:
        return board
    page = upstream['employer_balance']
    goal = number(request, 'cash_goal', lower=0, upper=10 ** 9)
    if 'need_by' not in request:
        raise ValueError('need_by is required when cash_goal is set')
    need_by = instant(request['need_by'])
    if need_by < at:
        raise ValueError('need_by must not precede the observation time')
    settled, ignored = basis(rows)
    picked = list(board['items'])
    capacity = max(0, board.get('capacity', len(picked)))
    on_time_net = sum(settled[key]['amount'] for key in picked
                      if key in settled and settled[key]['available'] <= need_by)
    shortfall = max(0.0, money(goal - on_time_net))
    reserved = reserve(page, picked, settled, need_by, capacity - len(picked)) \
        if shortfall > EPSILON else []
    chosen = picked + reserved
    late_net = sum(settled[key]['amount'] for key in chosen
                   if key in settled and settled[key]['available'] > need_by)
    cards = [card(page, key, settled.get(key), need_by, FIRST_SCREEN) for key in picked]
    cards += [card(page, key, settled[key], need_by, LATE_RESERVE) for key in reserved]
    redeemable = reconcile(cards,
                           [redeem(entry) for entry in cards if entry['basis'] is not None])
    sectors = {}
    for entry in cards:
        sectors[entry['sector']] = sectors.get(entry['sector'], 0) + 1
    reasons = {key: reason for key, reason in board['reasons'].items() if key not in chosen}
    cash = {'goal': money(goal), 'need_by': need_by,
            'on_time_net': money(on_time_net),
            'late_net': money(late_net),
            'shortfall': money(shortfall),
            'status': 'met' if shortfall <= EPSILON else 'shortfall',
            'capacity': capacity, 'first_screen': len(picked),
            'remaining': capacity - len(chosen), 'reserved': reserved,
            'unfunded': [key for key in picked if key not in settled],
            'ignored': ignored}
    return outcome(chosen, reasons=reasons, terminal=board.get('terminal'),
                   cards=cards, sectors=sectors, capacity=capacity, cash=cash,
                   redeemable=redeemable)
