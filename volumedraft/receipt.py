"""记录工作端分片回执的计划版本、样本身份与训练资料。"""

import hashlib
from dataclasses import dataclass, field

from .material import Material, exact

def _label(value, kind):
    if not isinstance(value,str) or not value:
        raise ValueError(f'{kind} must be a nonempty label')
    return value

def _canonical(fraction):
    return f'{fraction.numerator}/{fraction.denominator}'

@dataclass(frozen=True)
class Receipt:
    plan: str
    sample: str
    features: tuple[object,...]
    target: object
    fingerprint: str = field(init=False,compare=False,default='')

    def __post_init__(self):
        object.__setattr__(self,'plan',_label(self.plan,'plan version'))
        object.__setattr__(self,'sample',_label(self.sample,'sample identity'))
        material = Material(tuple(self.features),self.target)
        object.__setattr__(self,'features',material.features)
        object.__setattr__(self,'target',material.target)
        payload = '|'.join([self.plan,self.sample,
                            ','.join(_canonical(v) for v in material.features),
                            _canonical(material.target)])
        object.__setattr__(self,'fingerprint',hashlib.sha256(payload.encode('utf-8')).hexdigest())

    def payload(self):
        """返回需比对身份的资料部分，不含所属计划版本。"""
        return (self.sample,self.features,self.target)

    def material(self):
        return Material(self.features,self.target)

def receipt(plan, sample, features, target):
    return Receipt(plan,sample,tuple(features),exact(target))

_ALIASES = {'plan':('plan','version','plan_version'), 'sample':('sample','name','sample_id','id'),
            'features':('features','x','inputs'), 'target':('target','y','label','value')}

def as_receipt(value):
    """接受 Receipt 或带 plan/sample/features/target 字段的映射，统一成分片回执。"""
    if isinstance(value,Receipt):
        return value
    if isinstance(value,dict) or hasattr(value,'keys'):
        keys = set(value.keys())
        picked = {}
        for field,aliases in _ALIASES.items():
            found = [name for name in aliases if name in keys]
            if not found:
                raise ValueError(f'receipt is missing {field!r}')
            picked[field] = value[found[0]]
        return Receipt(picked['plan'],picked['sample'],tuple(picked['features']),picked['target'])
    if isinstance(value,(tuple,list)) and len(value) == 4:
        return Receipt(value[0],value[1],tuple(value[2]),value[3])
    raise ValueError('expected a training receipt')
