from ..semantics import categories, magnitudes, page_records, update_impact, use_filters
from .contracts import Field, live


def cash_settlement_distribution(records):
    snapshot = {}
    job_samples = (item['job'] for item in records)
    snapshot['job'] = categories(job_samples)
    amount_samples = (item['amount'] for item in records)
    snapshot['amount'] = magnitudes(amount_samples)
    available_samples = (item['available'] for item in records)
    snapshot['available'] = magnitudes(available_samples)
    batch_samples = (item['batch'] for item in records)
    snapshot['batch'] = categories(batch_samples)
    return snapshot


def review(previous, proposed):
    impact = update_impact(previous, proposed, metrics=cash_settlement_distribution)
    impact["prior_warnings"] = cash_settlement_warnings(previous)
    impact["current_warnings"] = cash_settlement_warnings(proposed)
    return impact


def cash_settlement_warnings(entries):
    warnings = []
    for entry in entries:
        signals = []
        if entry['amount'] < 0:
            signals.append('settlement_amount_below_minimum_range')
        if signals:
            warnings.append({'id': entry['id'], 'conditions': signals})
    return warnings


def cash_settlement_filters(record, query):
    if 'job' in query and record.get('job') != query['job']:
        return False
    if 'batch' in query and record.get('batch') != query['batch']:
        return False
    if 'amount_minimum' in query:
        threshold = query['amount_minimum']
        if 'amount' not in record or record['amount'] < threshold:
            return False
    if 'amount_maximum' in query:
        threshold = query['amount_maximum']
        if 'amount' not in record or record['amount'] > threshold:
            return False
    if 'available_minimum' in query:
        threshold = query['available_minimum']
        if 'available' not in record or record['available'] < threshold:
            return False
    if 'available_maximum' in query:
        threshold = query['available_maximum']
        if 'available' not in record or record['available'] > threshold:
            return False
    return True


def normalize_cash_settlement_filters(options):
    filters = {}
    if 'job' in options:
        filters['job'] = Field('job', 'text', True).parse(options['job'])
    if 'batch' in options:
        filters['batch'] = Field('batch', 'text', True).parse(options['batch'])
    if 'amount_minimum' in options:
        filters['amount_minimum'] = Field('amount_minimum', 'decimal', True).parse(options['amount_minimum'])
    if 'amount_maximum' in options:
        filters['amount_maximum'] = Field('amount_maximum', 'decimal', True).parse(options['amount_maximum'])
    if 'amount_minimum' in filters and 'amount_maximum' in filters:
        if filters['amount_minimum'] > filters['amount_maximum']:
            raise ValueError('amount:invalid_range')
    if 'available_minimum' in options:
        filters['available_minimum'] = Field('available_minimum', 'instant', True).parse(options['available_minimum'])
    if 'available_maximum' in options:
        filters['available_maximum'] = Field('available_maximum', 'instant', True).parse(options['available_maximum'])
    if 'available_minimum' in filters and 'available_maximum' in filters:
        if filters['available_minimum'] > filters['available_maximum']:
            raise ValueError('available:invalid_range')
    return filters


def browse(rows, options, at):
    offset, limit, after_id = use_filters(options, {
        'job',
        'batch',
        'amount_minimum',
        'amount_maximum',
        'available_minimum',
        'available_maximum',
    })
    query = normalize_cash_settlement_filters(options)
    matching = [record for record in rows if live(record, at) and cash_settlement_filters(record, query)]
    return page_records(matching, offset, limit, after_id)
