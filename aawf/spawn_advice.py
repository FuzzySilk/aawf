"""Optional one-split model of the measured value of adding a worker."""
import math


FEATURES=('independence','expected_information_gain','task_size','uncertainty','coordination_cost','execution_cost')


def heuristic(metadata):
    a,b,c,d,e,f=(metadata[key] for key in FEATURES)
    return a*b*c*d-e-f


def validate(model):
    if (not isinstance(model,dict) or set(model)!={'version','feature','threshold','below','above'}
            or type(model['version']) is not int or model['version']!=1 or model['feature'] not in FEATURES
            or any(type(model[k]) not in (int,float) or not math.isfinite(model[k]) for k in ('threshold','below','above'))
            or not 0<=model['threshold']<=1):
        raise ValueError('Invalid version 1 spawn adviser')
    return model


def prediction(model, metadata):
    return model['below' if metadata[model['feature']]<=model['threshold'] else 'above']


def fit(training):
    if not training:
        raise ValueError('Training requires measured pairs')
    deltas=[r['spawn']['utility']-r['direct']['utility'] for r in training]
    best=None
    for feature in FEATURES:
        values=sorted({r['metadata'][feature] for r in training})
        for threshold in [1.0,*[(a+b)/2 for a,b in zip(values,values[1:])]]:
            groups=[[],[]]
            for row,delta in zip(training,deltas):
                groups[int(row['metadata'][feature]>threshold)].append(delta)
            default=sum(deltas)/len(deltas)
            means=[sum(g)/len(g) if g else default for g in groups]
            loss=sum((v-mean)**2 for g,mean in zip(groups,means) for v in g)
            if best is None or loss<best[0]:
                best=(loss,dict(version=1,feature=feature,threshold=threshold,below=means[0],above=means[1]))
    return best[1]
