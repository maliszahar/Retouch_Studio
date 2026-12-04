"""RAM diagnostics on synthetic masks; no GPU/Photoshop accuracy claims."""
import base64
from io import BytesIO
from pathlib import Path
import sys
import numpy as np
from PIL import Image

ENGINE=Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
from sam31_diagnostics import SeparationDiagnostics, COLOURS
import sam31_worker as sam
import sam31_contact as contact
from test_contact_2019 import anchor_scene


def rgba(view):
    return np.asarray(Image.open(BytesIO(base64.b64decode(view['overlay']))).convert('RGBA'))


def scene():
    base,band,local=anchor_scene()
    general=np.maximum.reduce(base).astype(np.uint8)*128
    proposal=contact.match_and_propose(base,band,local,[.9,.9])
    patch={**proposal,'pair':(0,1),'box':(0,0,200,180)}
    return base,general,patch


def test_diagnostics_do_not_change_exports_and_create_no_files(tmp_path,monkeypatch):
    base,general,patch=scene()
    args=(np.zeros((180,200,3),np.uint8),general,[5,11],base,[.9,.9],[patch],
          {'attempted':1,'accepted':1,'rejected':0})
    monkeypatch.chdir(tmp_path)
    plain=sam.export_people(*args)
    debug=sam.export_people(*args,diagnostics=SeparationDiagnostics(general.shape))
    assert {k:v for k,v in debug.items() if k!='diagnostics'}==plain
    assert not list(tmp_path.iterdir())
    assert [v['key'] for v in debug['diagnostics']['views']]==['sam','baseline','contact','changed','fringe','final']
    views={v['key']:v for v in debug['diagnostics']['views']}
    assert views['changed']['pixels']==36
    assert np.count_nonzero(rgba(views['changed'])[:,:,3])==36
    assert views['fringe']['pixels']==0


def test_final_numbering_not_sam_order_and_no_mask_mutation():
    base,general,_=scene()
    before=base.copy()
    # Source order is right person, left person. Final sort reverses it.
    d=SeparationDiagnostics(general.shape)
    result=sam.export_people(np.zeros((180,200,3),np.uint8),general,[70,90],base[::-1],[.9,.9],diagnostics=d)
    assert [p['sam31_id'] for p in result['people']]==[90,70]
    view=next(v for v in result['diagnostics']['views'] if v['key']=='sam')
    assert tuple(rgba(view)[50,50,:3])==COLOURS[0]
    assert tuple(rgba(view)[50,150,:3])==COLOURS[1]
    assert np.array_equal(before,base)


def test_one_pixel_highlight_survives_bounded_preview():
    d=SeparationDiagnostics((100,4096))
    mask=np.zeros((100,4096),bool);mask[11,13]=True
    d.highlight('changed','Changed',mask,(255,0,0),1)
    view=d.finish([])['views'][0]
    assert d.size==(1024,25)
    assert view['pixels']==1 and rgba(view)[:,:,3].any()


def test_upstream_overlap_and_omitted_object_are_not_hidden():
    d=SeparationDiagnostics((20,20))
    masks=np.zeros((2,20,20),bool);masks[0,:10,:10]=True;masks[1,5:15,5:15]=True
    d.ownership('sam','SAM',masks,[4,9])
    view=d.finish([{'sam31_id':4}])['views'][0]
    out=rgba(view)
    assert tuple(out[7,7,:3])==(255,235,0)
    assert tuple(out[12,12,:3])==(160,160,160)
    assert out[19,19,3]==0


def test_accepted_contact_observer_does_not_change_proposal():
    base,band,local=anchor_scene();traces=[]
    plain=contact.match_and_propose(base,band,local,[.9,.9])
    debug=contact.match_and_propose(base,band,local,[.9,.9],on_diagnostic=traces.append)
    assert np.array_equal(plain['domain'],debug['domain'])
    assert traces[0]['reason']=='accepted' and len(traces[0]['anchors'])==2
    assert not np.any(traces[0]['anchors'][0]&band)
    d=SeparationDiagnostics((360,400))
    d.contact((0,0,400,360),band,traces[0])
    view=d.finish([])['views'][0]
    assert view['source_box']==[0,0,400,360] and view['reason']=='accepted'
    assert rgba(view).shape==(360,400,4)


def test_rejected_contact_still_has_diagnostic_without_mutating_masks():
    base,band,local=anchor_scene();traces=[];before=base.copy()
    assert contact.match_and_propose(base,band,local[:1],[.9],on_diagnostic=traces.append) is None
    assert traces[0]['reason']=='object_count'
    d=SeparationDiagnostics(base.shape[1:]);d.contact((0,0,200,180),band,traces[0])
    assert d.finish([])['views'][0]['reason']=='object_count'
    assert np.array_equal(before,base)


def test_no_people_and_zero_changes_are_valid():
    general=np.full((20,30),128,np.uint8)
    result=sam.export_people(np.zeros((20,30,3),np.uint8),general,[],np.zeros((0,20,30),bool),[],
                             diagnostics=SeparationDiagnostics(general.shape))
    assert result['people']==[]
    assert len(result['diagnostics']['views'])==6
    assert all(not rgba(v)[:,:,3].any() for v in result['diagnostics']['views'])


def test_crop_diagnostics_use_rounded_native_coordinates_and_all_rejections(tmp_path,monkeypatch):
    base,band,local=anchor_scene()
    monkeypatch.setattr(contact,'plan_contacts',lambda m,g:[{'pair':(0,1),'grid_box':(0,0,200,180),'band':band}])
    general=np.maximum.reduce(base).astype(np.uint8)*128
    d=SeparationDiagnostics(general.shape)
    monkeypatch.chdir(tmp_path)
    patches,audit=contact.refine_contacts(np.zeros((180,200,3),np.uint8),general,base,
                                          lambda im:([9],local[:1],[.9]),diagnostics=d)
    assert not patches and audit['rejected']==1
    assert d.contacts[0]['reason']=='object_count'
    assert not list(tmp_path.iterdir())


def test_package_contains_diagnostics_and_exact_current_sources():
    import json,zipfile
    version=json.loads((ENGINE/'manifest.json').read_text())['version']
    with zipfile.ZipFile(ENGINE.parents[1]/f'Retouch_Studio_{version}_full.zip') as z:
        for name in ('sam31_diagnostics.py','sam31_contact.py','sam31_worker.py','workflow_state.js','workflow_panel.js'):
            assert z.read('local_engine/'+name)==(ENGINE/name).read_bytes()


def test_readouts_are_inside_sidebar_not_hidden_hints_or_collapsed_troubleshooting():
    from test_compact_ui_2011 import Structure
    ui=Structure((ENGINE/'index.html').read_text())
    for name in ('workflowDiagnosticSummary','workflowDiagnosticLegend','workflowCoverage','workflowDiagnosticNotice'):
        item=ui.ids[name]
        assert item['tag']=='div'
        assert 'hint' not in item['attrs'].get('class','').split()
        assert 'workflow-readout' in item['attrs']['class'].split()
        assert 'peopleWorkflow' in item['ancestors']
        assert 'collapseBody1' not in item['ancestors']
    assert 'workflowDiagnostics' in ui.ids['workflowDiagnosticSummary']['ancestors']
    assert ui.ids['workflowDiagnosticSummary']['attrs']['aria-live']=='polite'


def test_readout_styles_and_markup_are_in_current_ccx():
    import json,zipfile
    version=json.loads((ENGINE/'manifest.json').read_text())['version']
    with zipfile.ZipFile(ENGINE.parent/f'Retouch_Studio_{version}.ccx') as z:
        for name in ('styles.css','workflow_panel.js','index.html'):
            assert z.read(name)==(ENGINE/name).read_bytes()
        assert b'workflowDiagnosticSummary' in z.read('index.html')
        assert b'.workflow-readout{display:block' in z.read('styles.css')
