from types import SimpleNamespace
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
import pytest
import dicomecho as d


def ds(**kwargs):
    value=Dataset()
    for key,item in kwargs.items(): setattr(value,key,item)
    return value


class Association:
    is_established=True
    released=False
    calls=0
    def __init__(self,handlers,fail=False): self.store=dict(handlers)[d.evt.EVT_C_STORE]; self.fail=fail
    def send_c_find(self,*args):
        yield ds(Status=0xFF00),ds(StudyInstanceUID='1.2.3',SeriesInstanceUID='1.2.3.4',SOPInstanceUID='1.2.3.4.5')
        yield ds(Status=0),None
    def send_c_get(self,*args):
        self.calls+=1
        if self.fail:
            yield ds(Status=0xA702),None
            return
        report=ds(StudyInstanceUID='1.2.3',SeriesInstanceUID='1.2.3.4',SOPInstanceUID='1.2.3.4.5',
                  PatientName='Synthetic^Patient',PatientBirthDate='19600102',ContentSequence=Sequence([ds(ValueType='TEXT',TextValue='Test')]))
        assert self.store(SimpleNamespace(dataset=report))==0
        yield ds(Status=0),None
    def release(self): self.released=True


def fake_network(monkeypatch,fail=False):
    state={}
    class AE:
        def __init__(self,**kwargs): pass
        def add_requested_context(self,*args): pass
        def associate(self,*args,**kwargs):
            state['association']=Association(kwargs['evt_handlers'],fail)
            assert kwargs['ext_neg']
            return state['association']
    monkeypatch.setattr(d,'AE',AE)
    return state


def test_find_identifiers_are_followed_by_actual_get(monkeypatch):
    state=fake_network(monkeypatch)
    result=d.retrieve_comprehensive_srs('pacs','PACS','1.2.3')
    assert result[0]['patient_name']=='Synthetic^Patient'
    assert result[0]['content']['observations']
    assert state['association'].calls==1 and state['association'].released


def test_get_failure_does_not_return_partial_measurements(monkeypatch):
    state=fake_network(monkeypatch,True)
    with pytest.raises(d.DicomError): d.retrieve_comprehensive_srs('pacs','PACS','1.2.3')
    assert state['association'].released


def test_unconfigured_pacs_fails_explicitly():
    with pytest.raises(d.DicomError): d.retrieve_comprehensive_srs('','PACS','1.2.3')
