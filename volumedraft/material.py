"""以精确分数保存训练资料并计算无截距线性头的平方损失。"""

from dataclasses import dataclass
from fractions import Fraction

def exact(value):
    if type(value) is bool or not isinstance(value,(int,Fraction)):
        raise ValueError('training values must be exact rationals')
    return Fraction(value)

def rate(value):
    if type(value) is bool or not isinstance(value,(int,Fraction)) or value <= 0:
        raise ValueError('step size must be positive rational')
    return Fraction(value)

def dot(parameters, features):
    if len(parameters) != len(features):
        raise ValueError('parameter and feature dimensions differ')
    return sum((p*x for p,x in zip(parameters,features,strict=True)),Fraction(0))

@dataclass(frozen=True)
class Material:
    features: tuple[Fraction,...]
    target: Fraction

    def __post_init__(self):
        try:
            features = tuple(exact(v) for v in self.features)
        except TypeError:
            raise ValueError('training features must be a sequence') from None
        if not features:
            raise ValueError('training material needs at least one feature')
        object.__setattr__(self,'features',features)
        object.__setattr__(self,'target',exact(self.target))

def mean_squared_loss(parameters, materials):
    materials = tuple(materials)
    if not materials:
        raise ValueError('loss needs at least one training sample')
    width = len(parameters)
    if any(len(m.features) != width for m in materials):
        raise ValueError('parameter and feature dimensions differ')
    total = sum(((dot(parameters,m.features)-m.target)**2 for m in materials),Fraction(0))
    return total / len(materials)

def gradient(parameters, materials):
    materials = tuple(materials)
    if not materials:
        raise ValueError('gradient needs at least one training sample')
    width = len(parameters)
    if any(len(m.features) != width for m in materials):
        raise ValueError('parameter and feature dimensions differ')
    total = [Fraction(0)] * width
    for material in materials:
        residual = dot(parameters,material.features) - material.target
        for j,x in enumerate(material.features):
            total[j] += 2 * residual * x
    return tuple(value / len(materials) for value in total)

def descend(parameters, gradient, step_size):
    step_size = rate(step_size)
    if len(parameters) != len(gradient):
        raise ValueError('parameter and gradient dimensions differ')
    return tuple(p - step_size * g for p,g in zip(parameters,gradient,strict=True))
