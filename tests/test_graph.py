import copy
import pytest

from nexusflow.graph import InvalidGraph, compare, get_path, validate, value_of
from .conftest import EXAMPLE


def test_example_valid():
    assert validate(EXAMPLE['spec'])==EXAMPLE['spec']


@pytest.mark.parametrize('input_spec',[
    None,{},[],{"start":"a"},{"nodes":[]},{"nodes":[{}]},
    {"start":"start","nodes":[]},
    {"start":"wrong","nodes":[{"id":"start","type":"start","next":"end"},{"id":"end","type":"end"}]},
    {"start":"start","nodes":[{"id":"start","type":"start","next":"end"},{"id":"end","type":"mystery"}]},
])
def test_invalid_spec_structural(input_spec):
    with pytest.raises((InvalidGraph,KeyError)):
        validate(input_spec)


@pytest.mark.parametrize('mutate',[
    lambda s:s['nodes'][0].update(id='Bad ID'),
    lambda s:s['nodes'][1].update(id='start'),
    lambda s:s['nodes'][1].update(operator='eval'),
    lambda s:s['nodes'][1].update(field='$.danger'),
    lambda s:s['nodes'][1].update(field='$.payload.x.__class__'),
    lambda s:s['nodes'][2].update(assign={'foo.bar':1}),
    lambda s:s['nodes'][2].update(assign={'value':'$.unknown.secret'}),
    lambda s:s['nodes'][2].update(assign={'object':{'a':1}}),
    lambda s:s['nodes'][3].update(message=''),
    lambda s:s['nodes'][3].update(message='a'*251),
    lambda s:s['nodes'][4].update(next='missing'),
    lambda s:s['nodes'][0].update(next='start'),
    lambda s:s['nodes'][1].update(extra='eval'),
    lambda s:s['nodes'][1].update(if_false='start'),
    lambda s:s['nodes'][5].update(type='shell'),
])
def test_invalid_graph_change(mutate):
    spec=copy.deepcopy(EXAMPLE['spec']);mutate(spec)
    with pytest.raises(InvalidGraph):validate(spec)


def test_unreachable_rejected():
    s=copy.deepcopy(EXAMPLE['spec'])
    s['nodes'].append({'id':'orphan','type':'end'})
    with pytest.raises(InvalidGraph,match='Disconnected'):validate(s)


def test_single_start():
    s=copy.deepcopy(EXAMPLE['spec']);s['nodes'].append({'id':'start2','type':'start','next':'done'})
    with pytest.raises(InvalidGraph,match='Exactly one'):validate(s)


@pytest.mark.parametrize(('path','want'),[
    ('$.payload.user.email','hello@example.org'),('$.payload.user.bad',None),
    ('$.payload.labels','VIP'),('$.vars.ready',True),('$.nope',None),
])
def test_json_path(path,want):
    ctx={'payload':{'user':{'email':'hello@example.org'},'labels':'VIP'},'vars':{'ready':True}}
    assert get_path(ctx,path)==want


def test_value_of_literals_and_paths():
    ctx={'payload':{'key':11},'vars':{}}
    assert value_of(ctx,'$.payload.key')==11
    assert value_of(ctx,'value')=='value'
    assert value_of(ctx,0)==0


@pytest.mark.parametrize(('left','op','right','want'),[
    (2,'eq',2,True),(2,'neq',2,False),(3,'gt',1,True),(3,'gte',3,True),
    (3,'lt',3,False),(2,'lte',2,True),('hello','contains','ell',True),
    (['one','two'],'contains','two',True),('ab','contains','z',False),
    (None,'exists',None,False),(0,'exists',None,True),('2','gte',1,False),
    (True,'gt',0,False),(0,'lt',True,False)
])
def test_compare(left,op,right,want):
    assert compare(left,op,right)==want
