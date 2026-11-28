from pynetdicom import AE, evt, build_role
import logging
import os
from pydicom.dataset import Dataset
from pynetdicom.sop_class import (
    ComprehensiveSRStorage,
    StudyRootQueryRetrieveInformationModelFind,
    StudyRootQueryRetrieveInformationModelGet,
    Verification
)
from typing import List, Dict, Optional
from copy import deepcopy
import pandas as pd
from math import log10, trunc


def get_studies(server_ip, server_aet, client_aet, port=4242, number=10):
    """
    Query DICOM server and return list of studies with proper error handling
    
    Args:
        server_ip (str): PACS server IP
        server_aet (str): PACS AE Title
        client_aet (str): Client AE Title
        port (int): DICOM port (default: 104)
    
    Returns:
        list: List of study datasets or None if error
    """
    if not server_ip:
        raise DicomError('Configure DICOM_SERVER before querying the PACS')
    ae = AE(ae_title=client_aet)
    ae.acse_timeout = 10
    ae.dimse_timeout = 30
    ae.network_timeout = 30
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelFind)
    
    studies = []
    
    try:
        # Explicit association handling (avoiding context manager issues)
        assoc = ae.associate(server_ip, port, ae_title=server_aet)
        
        if not assoc.is_established:
            print(f"Association failed with {server_aet}")
            if assoc.is_rejected:
                print(f"Rejection reason: {assoc.rejected_permanent_or_transient}")
            return None
            
        try:
            ds = Dataset()
            ds.QueryRetrieveLevel = "STUDY"
            ds.StudyInstanceUID = ''
            ds.StudyDate = ''
#            ds.StudyDescription = ''
            ds.PatientName = ''
#            ds.PatientID = ''
            ds.PatientBirthDate = ''  # (0010,0030) - Format: 'YYYYMMDD'
#            ds.PatientSex = ''        # (0010,0040) - Values: 'M', 'F', 'O' (Other), or empty
#            ds.StationName = ''
#            ds.ManufacturerModelName = ''
#            ds.Manufacturer = ''
            
            responses = assoc.send_c_find(ds, StudyRootQueryRetrieveInformationModelFind)
            for status, identifier in responses:
                if status and status.Status in (0xFF00, 0xFF01) and identifier:
                    studies.append(identifier)
                    
        finally:
            # Always release the association
            assoc.release()
            
    except Exception as e:
        print(f"DICOM query failed: {str(e)}")
        return None
    
    return studies
  


def has_comprehensive_sr(server_ip, server_aet, study_instance_uid, client_aet='MY_CLIENT', port=104):
    """
    Check if a study contains Comprehensive SR reports
    
    Args:
        server_ip (str): PACS server IP
        server_aet (str): PACS AE Title
        study_instance_uid (str): Study Instance UID to check
        client_aet (str): Client AE Title (default: 'MY_CLIENT')
        port (int): DICOM port (default: 104)
    
    Returns:
        bool: True if study contains Comprehensive SR, False otherwise
        int: Number of Comprehensive SRs found (optional - see below)
    """
    if not server_ip:
        raise DicomError('Configure DICOM_SERVER before querying the PACS')
    ae = AE(ae_title=client_aet)
    ae.acse_timeout = 10
    ae.dimse_timeout = 30
    ae.network_timeout = 30
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelFind)
    ae.add_requested_context(ComprehensiveSRStorage)
    
    try:
        assoc = ae.associate(server_ip, port, ae_title=server_aet)
        if not assoc.is_established:
            print(f"Association failed with {server_aet}")
            return False  # or (False, 0) if using count version
            
        try:
            # Query for Comprehensive SR series in this study
            ds = Dataset()
            ds.QueryRetrieveLevel = "SERIES"
            ds.StudyInstanceUID = study_instance_uid
            ds.Modality = 'SR'
            ds.SOPClassUID = ComprehensiveSRStorage  # Specific to Comprehensive SR
            
            responses = assoc.send_c_find(ds, StudyRootQueryRetrieveInformationModelFind)
            
            # Count how many Comprehensive SRs we find
            sr_count = 0
            for status, identifier in responses:
                if status and status.Status in (0xFF00, 0xFF01) and identifier:
                    sr_count += 1
                    # If you just want to know if ANY exist, you could return True here
            
            return sr_count > 0  # Returns True/False
            # Alternatively return sr_count if you want the actual count
            
        finally:
            assoc.release()
            
    except Exception as e:
        print(f"Error checking for Comprehensive SR: {str(e)}")
        return False  # or (False, 0)
      
      


class DicomError(ValueError):
    pass


def retrieve_comprehensive_srs(server_ip, server_aet, study_instance_uid, client_aet='ECHODATA', port=104):
    """Query SR identifiers, then retrieve actual datasets using C-GET/C-STORE.

    Some legacy PACS include ContentSequence in C-FIND responses; retain that
    compatibility without assuming a standard C-FIND response is a complete SR.
    """
    if not server_ip:
        raise DicomError('Configure DICOM_SERVER before querying the PACS')
    ae = AE(ae_title=client_aet)
    ae.acse_timeout, ae.dimse_timeout, ae.network_timeout = 10, 30, 30
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelFind)
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelGet)
    ae.add_requested_context(ComprehensiveSRStorage)
    datasets = {}
    expected = set()
    def store(event):
        ds = event.dataset
        if (str(ds.get('SOPInstanceUID', '')) not in expected or
                str(ds.get('StudyInstanceUID', '')) != str(study_instance_uid) or
                not ds.get('ContentSequence')):
            return 0xC000
        datasets[str(ds.SOPInstanceUID)] = ds
        return 0x0000
    assoc = ae.associate(server_ip, port, ae_title=server_aet,
                         ext_neg=[build_role(ComprehensiveSRStorage, scp_role=True)],
                         evt_handlers=[(evt.EVT_C_STORE, store)])
    if not assoc.is_established:
        raise DicomError('PACS association failed')
    try:
        query = Dataset()
        query.QueryRetrieveLevel = 'IMAGE'
        query.StudyInstanceUID = study_instance_uid
        query.SeriesInstanceUID = ''
        query.SOPInstanceUID = ''
        query.Modality = 'SR'
        query.SOPClassUID = ComprehensiveSRStorage
        for name in ['StudyDate', 'StudyDescription', 'PatientName', 'PatientID', 'PatientBirthDate',
                     'PatientSex', 'StationName', 'ManufacturerModelName', 'Manufacturer',
                     'VerificationFlag', 'ContentDate', 'ContentTime']:
            setattr(query, name, '')
        identifiers = []
        find_complete = False
        for status, identifier in assoc.send_c_find(query, StudyRootQueryRetrieveInformationModelFind):
            if not status:
                raise DicomError('PACS query timed out')
            if status.Status in (0xFF00, 0xFF01) and identifier:
                if len(identifiers) >= 16:
                    raise DicomError('More than 16 SR instances; narrow the study selection')
                identifiers.append(identifier)
            elif status.Status == 0:
                find_complete = True
            else:
                raise DicomError('PACS rejected the SR query')
        if not find_complete:
            raise DicomError('PACS query did not complete')
        for identifier in identifiers:
            uid = str(identifier.get('SOPInstanceUID', ''))
            if not uid:
                raise DicomError('PACS response omitted SOPInstanceUID')
            if identifier.get('ContentSequence'):
                datasets[uid] = identifier
                continue
            series = identifier.get('SeriesInstanceUID', '')
            if not series:
                raise DicomError('PACS response omitted SeriesInstanceUID; cannot retrieve SR')
            expected.add(uid)
            retrieve = Dataset()
            retrieve.QueryRetrieveLevel = 'IMAGE'
            retrieve.StudyInstanceUID = study_instance_uid
            retrieve.SeriesInstanceUID = series
            retrieve.SOPInstanceUID = uid
            complete = False
            for status, _ in assoc.send_c_get(retrieve, StudyRootQueryRetrieveInformationModelGet):
                if not status or status.Status not in (0xFF00, 0xFF01, 0):
                    raise DicomError('SR retrieval failed; enable C-GET and Storage SCP role negotiation on the PACS')
                if status.Status == 0:
                    complete = True
            if not complete or uid not in datasets:
                raise DicomError('PACS returned no complete SR dataset')
        results = []
        fields = {'sop_instance_uid':'SOPInstanceUID', 'content_date':'ContentDate', 'content_time':'ContentTime',
                  'verification_status':'VerificationFlag', 'study_date':'StudyDate', 'study_description':'StudyDescription',
                  'patient_name':'PatientName', 'patient_id':'PatientID', 'patient_birth_date':'PatientBirthDate',
                  'patient_sex':'PatientSex', 'station_name':'StationName', 'model_name':'ManufacturerModelName', 'manufacturer':'Manufacturer'}
        for dataset in datasets.values():
            item = {key: str(dataset.get(tag, '')) for key, tag in fields.items()}
            item['content'] = extract_sr_content(dataset)
            results.append(item)
        return results
    finally:
        assoc.release()


def extract_sr_content(dataset: Dataset) -> Dict:
    """Enhanced SR content extractor that digs into nested structures"""
    def parse_content_item(item):
        """Recursively parse content sequence items"""
        result = {
            'concept': item.get('ConceptNameCodeSequence', [{}])[0].get('CodeMeaning', ''),
            'value_type': item.get('ValueType', ''),
            'value': '',
            'nested': []
        }
        
        # Handle different value types
        if result['value_type'] == 'TEXT':
            result['value'] = str(item.get('TextValue', ''))
        elif result['value_type'] == 'NUM':
            num_seq = item.get('MeasuredValueSequence', [{}])[0]
            result['value'] = f"{num_seq.get('NumericValue', '')} {num_seq.get('MeasurementUnitsCodeSequence', [{}])[0].get('CodeValue', '')}"
        elif result['value_type'] == 'CODE':
            result['value'] = item.get('ConceptCodeSequence', [{}])[0].get('CodeMeaning', '')
        
        # Recursively handle nested content
        if hasattr(item, 'ContentSequence'):
            for nested_item in item.ContentSequence:
                result['nested'].append(parse_content_item(nested_item))
        
        return result

    content = {
        'title': str(dataset.get('DocumentTitle', '')),
        'observations': []
    }
    
    try:
        if hasattr(dataset, 'ContentSequence'):
            for top_item in dataset.ContentSequence:
                content['observations'].append(parse_content_item(top_item))
    except Exception as e:
        print(f"Error extracting SR content: {str(e)}")
    
    return content
  
## recursive extraction of data from nested json
def decode(data, context=None):

    if context:
        newcontext = deepcopy(context)
    else:
        newcontext = {}
   
    if isinstance(data, dict):
        if data.get('value_type')=='NUM':
            if ' ' in data.get('value'):
                newcontext['Value'], newcontext['Units'] = data.get('value').split(' ', 1)
            else: 
                newcontext['Value'], newcontext['Units'] = data.get('value'), ''
            newcontext['measurement'] = data.get('concept')
            newcontext.update(decode(data.get('nested')))
            return(deepcopy(newcontext))
           
        if data.get('value_type') and data.get('concept'):
            newcontext[data.get('concept')] = data.get('value')

        if data.get('nested') and data.get('nested')!=[]:
            return(decode(data.get('nested'), deepcopy(newcontext)))
                
    if isinstance(data, list):
        non_context_items=[]
        for item in data:
            if item.get('value_type')!='NUM' and item.get('nested')==[]:
  #              print(item)
                newcontext[item.get('concept')] = item.get('value')
            else:
                non_context_items.append(item)
        if non_context_items==[]: return(deepcopy(newcontext))
        decoded_items = []
        for item in non_context_items:
            decoded = decode(item, deepcopy(newcontext))
            if isinstance(decoded, list): decoded_items.extend(decoded)
            else: decoded_items.append(decoded)
        return(decoded_items)
        
        

    return(deepcopy(newcontext))

            

# removes duplicates and values that were used to derive derived values (and put them in "derived_from" list in derived value)
def unique_decode(l):
    decoded = decode(l)
    if isinstance(decoded, dict):
        decoded = [decoded]
    decoded = [item for item in decoded if isinstance(item, dict)]
    unique = []
    derivated = []

    # makes list of "aggregated" results (mean, last etc.)
    for item in decoded:
        if item.get('Derivation') or item.get('Selection Status'):
            item_copy = item.copy()
            item_copy.pop('Derivation', None)
            item_copy.pop('Selection Status', None)
            item_copy.pop('Value', None)
            derivated.append(item_copy)
            for orig_item in decoded:
                orig_item_copy = orig_item.copy()
                deriv_value = orig_item_copy.pop('Value', None)
                if orig_item_copy == item_copy:
                    if item.get('Derivated_from'):
                        item['Derivated_from'].append(orig_item.get('Value'))
                    else:
                        item['Derivated_from'] = [orig_item.get('Value')]
            derivated.append(item_copy)

    # makes list of unique results (excluding those used for derivation of mean, last etc.)
    for item in decoded:
        if item not in unique:
            item_copy = item.copy()
            item_copy.pop('Value', None)
            if item_copy not in derivated:
                unique.append(item)
    
    return(unique)


from dicom_mapping import dicom_to_echo
