"""把分步训练结果转成可观察的 JSON 形状。"""

from . import material as training

def as_fraction(values):
    return tuple(str(value) for value in values)

def confirmation(record):
    return {'step':record.index,'plan':record.plan,'names':record.names,
            'gradient':as_fraction(record.gradient),
            'parameters':as_fraction(record.parameters),
            'remaining':record.remaining.as_dict(),
            'loss':str(record.loss)}

def round_report(round_):
    rows = [confirmation(record) for record in round_.confirmed]
    report = {'version':round_.version,'steps':rows,'status':round_.status,
              'allowance':round_.allowance().as_dict()}
    if round_.status == 'open':
        report['next'] = list(round_.names)
    return report

def number(value):
    return str(training.exact(value))
