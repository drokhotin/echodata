import pandas as pd
import pytest
import dicom_mapping as m


def row(**changes):
    data={'code':'RA_Area', 'coefficient':1, 'precision':1, 'fields':'FS, M, IM', 'priority':'',
          'Finding.Site':'Right Atrium', 'measurement':'Right Atrium Systolic Area', 'Image.Mode':'2D mode', 'Units':'cm2'}
    data.update(changes)
    return data


def observation(**changes):
    data={'Finding Site':'Right Atrium','measurement':'Right Atrium Systolic Area','Image Mode':'2D mode', 'Units':'cm2','Value':41.78}
    data.update(changes)
    return data


def mapping(monkeypatch, rows):
    monkeypatch.setattr(m.pd, 'read_excel', lambda *a,**k: pd.DataFrame(rows))


def test_ra_area_correct_value_and_provenance(monkeypatch):
    mapping(monkeypatch,[row()])
    echo, details=m.dicom_to_echo([observation()],{},'unused')
    assert echo['RA_AREA']==41.8
    assert details['RA_AREA']['source_value']==41.78
    assert details['RA_AREA']['mapping_row']==2


@pytest.mark.parametrize('coefficient', [2,3])
def test_observed_ra_multiplier_is_rejected(monkeypatch,coefficient):
    mapping(monkeypatch,[row(coefficient=coefficient)])
    with pytest.raises(m.MappingError,match='priority, not coefficient'):
        m.dicom_to_echo([observation()],{},'unused')


def test_zero_and_default_precision(monkeypatch):
    mapping(monkeypatch,[row(precision='')])
    assert m.dicom_to_echo([observation(Value=0)],{},'unused')[0]['RA_AREA']==0


def test_highest_priority_wins_with_consistent_metadata(monkeypatch):
    mapping(monkeypatch,[row(priority='',measurement='Area'),row(priority=3)])
    echo,details=m.dicom_to_echo([observation(measurement='Area',Value=30),observation()],{},'unused')
    assert echo['RA_AREA']==41.8
    assert details['RA_AREA']['priority']==3
    assert details['RA_AREA']['mapping_row']==3


def test_conflicting_same_priority_fails(monkeypatch):
    mapping(monkeypatch,[row()])
    with pytest.raises(m.MappingError,match='conflicting'):
        m.dicom_to_echo([observation(Value=30),observation()],{},'unused')


def test_identical_duplicates_allowed(monkeypatch):
    mapping(monkeypatch,[row()])
    assert m.dicom_to_echo([observation(),observation()],{},'unused')[0]['RA_AREA']==41.8


def test_units_checked_even_when_not_in_matching_fields(monkeypatch):
    mapping(monkeypatch,[row()])
    with pytest.raises(m.MappingError,match='units'):
        m.dicom_to_echo([observation(Units='mm2')],{},'unused')


def test_warn_and_skip_invalid_rows_and_measurements(monkeypatch):
    mapping(monkeypatch, [
        row(coefficient=3),
        row(code='LV_DIA_EE_LAT', measurement='E/e lateral', Units='1'),
        row(code='CONFLICTING', measurement='Conflicting'),
        row(code='INVALID_NUMBER', measurement='Invalid number'),
        row(code='VALID', measurement='Valid'),
    ])
    warnings = []
    echo, details = m.dicom_to_echo([
        observation(), observation(measurement='E/e lateral', Units='cm/s'),
        observation(measurement='Conflicting', Value=30), observation(measurement='Conflicting'),
        observation(measurement='Invalid number', Value='bad'), observation(measurement='Valid'),
    ], {}, 'unused', warnings=warnings)
    assert echo == {'VALID': 41.8}
    assert list(details) == ['VALID']
    assert len(warnings) == 4
    assert 'RA_AREA' in warnings[0]
    assert 'Row 3 (LV_DIA_EE_LAT)' in warnings[1] and 'SR: cm/s, expected: 1' in warnings[1]
    assert 'INVALID_NUMBER' in warnings[2] and 'nonnumeric' in warnings[2]
    assert 'CONFLICTING' in warnings[3] and 'conflicting' in warnings[3]


@pytest.mark.parametrize('value',[float('nan'),float('inf'),'bad'])
def test_invalid_measurement_rejected(monkeypatch,value):
    mapping(monkeypatch,[row()])
    with pytest.raises(m.MappingError): m.dicom_to_echo([observation(Value=value)],{},'unused')


@pytest.mark.parametrize('changes',[{'precision':1.5},{'precision':-1},{'coefficient':-1},{'priority':'bad'}, {'fields':'UNKNOWN'}])
def test_invalid_mapping_rejected(monkeypatch,changes):
    mapping(monkeypatch,[row(**changes)])
    with pytest.raises(m.MappingError): m.load_mapping('unused')


def test_absent_optional_matching_attribute_is_valid(monkeypatch):
    mapping(monkeypatch,[row(fields='FS, M, MM', **{'Measurement.Method':''})])
    assert m.dicom_to_echo([observation()],{},'unused')[0]['RA_AREA']==41.8


def test_coded_wall_motion_uses_observation_not_workbook_sample(monkeypatch):
    mapping(monkeypatch,[row(code='LV_WMA_B_AS',fields='FS, WS',measurement='',Units='',
        **{'Finding.Site':'Myocardial Wall','Wall.Segment':'basal segment','Cardiac.Wall.Motion':'Akinesis'})])
    obs={'Finding Site':'Myocardial Wall','Wall Segment':'basal segment','Cardiac Wall Motion':'Normal wall motion'}
    assert m.dicom_to_echo([obs],{},'unused')[0]['LV_WMA_B_AS']=='Normal wall motion'
