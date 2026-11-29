"""UI handoff contract with synthetic transport; no inference claims."""
import os
import pytest
pytest.importorskip('playwright.sync_api')
from playwright.sync_api import sync_playwright, expect
from tests.backlot.test_ui_bug_bash import staged_backlot_server


def test_projects_menu_refreshes_agent_created_projects_without_losing_selection(staged_backlot_server):
    """The current project picker refresh preserves the open project's selection/revision."""
    projects=[{'project_id':'shared-a','title':'Selected JSON project'}]
    state={'revision':0,'edit_sha256':'a'*64,'undo':[],'redo':[],'events':[],
           'edit_decisions':{'version':'1.0','render_runtime':'ffmpeg','cuts':[], 'audio_tracks':[],
             'cues':[],'sources':{},'output':{'ratio':'16:9','fps':24,'fit':'pad'},
             'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
    project_reads=[]
    def project_list(route):
        project_reads.append(route.request.method)
        route.fulfill(json=projects)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        page.route('**/api/studio/editor/projects',project_list)
        page.route('**/api/studio/editor/shared-a',lambda route:route.fulfill(json=state))
        page.route('**/api/studio/comfy-history/projects/shared-a',lambda route:route.fulfill(json={'reports':[]}))
        page.goto(staged_backlot_server+'/studio?project=shared-a#library')
        expect(page.locator('#project-select')).to_have_value('shared-a')
        expect(page.locator('#edit-revision')).to_have_text('Revisión 0')
        projects.append({'project_id':'shared-b','title':'Created through another client'})
        page.locator('#main-nav [data-module="projects"]').click()
        page.locator('#refresh-status').click()
        expect(page.locator('#project-select option[value="shared-b"]')).to_have_count(1)
        expect(page.locator('#project-select')).to_have_value('shared-a')
        expect(page.locator('#edit-revision')).to_have_text('Revisión 0')
        assert len(project_reads)>=2
        browser.close()

def test_rendered_preview_survives_save_but_content_edit_invalidates_it(staged_backlot_server):
    """Synthetic transport checks preview identity; no FFmpeg/media claim."""
    state = {'revision':0,'edit_sha256':'a'*64,'render_sha256':'a'*64,'undo':[],'redo':[],'events':[],
             'edit_decisions':{'version':'1.0','render_runtime':'ffmpeg',
                'cuts':[{'id':'clip-1','source':'assets/clip.mp4','source_id':'source-1',
                         'in_seconds':0,'out_seconds':4,'speed':1,'muted':False,'gain':1,
                         'fade_in':0,'fade_out':0,'start_seconds':0}],
                'audio_tracks':[],'cues':[],
                'sources':{'source-1':{'path':'assets/clip.mp4','original_name':'clip.mp4',
                    'kind':'video','duration':4,'audio':False,'sha256':'c'*64}},
                'output':{'ratio':'16:9','fps':24,'fit':'pad'},
                'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
    job = {'status':'completed','attempt':'fixture','revision':0,'edit_sha256':'a'*64,
           'render_sha256':'a'*64,'current':True,'preview':True,
           'url':'/fixture-editor-preview.mp4','subtitle_mode':'none'}
    calls=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[{'project_id':'save-fixture','title':'JSON fixture'}]))
        page.route('**/api/studio/editor/save-fixture',lambda route:route.fulfill(json=state))
        def render(route):
            if route.request.method=='POST':
                calls.append(route.request.post_data_json)
                route.fulfill(json={'status':'completed','preview':True})
            else:
                route.fulfill(json=job)
        page.route('**/api/studio/editor/save-fixture/render',render)
        page.route('**/fixture-editor-preview.mp4',lambda route:route.fulfill(status=204))
        def command(route):
            data=route.request.post_data_json
            assert data['revision']==state['revision']
            state['revision']+=1
            if data['operation']=='output':
                state['edit_sha256']='b'*64
                state['render_sha256']='b'*64
                state['edit_decisions']['output']['ratio']=data['ratio']
            route.fulfill(json=state)
        page.route('**/api/studio/editor/save-fixture/command',command)
        page.goto(staged_backlot_server+'/studio?project=save-fixture#video')
        expect(page.locator('#preview-refresh')).to_be_enabled()
        page.locator('#preview-refresh').click()
        expect(page.locator('#preview-video')).to_have_attribute('src','/fixture-editor-preview.mp4',timeout=5000)
        assert calls==[{'revision':0,'preview':True}]
        page.locator('#edit-save').click()
        expect(page.locator('#edit-revision')).to_contain_text('1')
        expect(page.locator('#preview-video')).to_have_attribute('src','/fixture-editor-preview.mp4')
        page.locator('#aspect-select').select_option('9:16')
        expect(page.locator('#edit-revision')).to_contain_text('2')
        expect(page.locator('#preview-video')).not_to_have_attribute('src','/fixture-editor-preview.mp4')
        expect(page.locator('#preview-status')).to_contain_text('El montaje cambió')
        browser.close()


@pytest.mark.parametrize('width,height', [(1280,720),(1920,1080),(2560,1440),(3440,1440),(640,720)])
def test_manual_editor_layout_and_shared_revision_controls(staged_backlot_server, width, height, tmp_path):
    """Current Studio layout and shared revision controls with synthetic state only."""
    from pathlib import Path
    import json
    state = {'revision':0, 'undo':[], 'redo':[], 'events':[], 'edit_decisions':{
        'version':'1.0', 'render_runtime':'ffmpeg', 'cuts':[], 'audio_tracks':[], 'cues':[], 'sources':{},
        'output':{'ratio':'16:9','fps':24,'fit':'pad'}, 'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page = browser.new_page(viewport={'width':width,'height':height})
        errors = []; page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/api/studio/editor/projects', lambda route: route.fulfill(json=[{'project_id':'ui-fixture','title':'Proyecto JSON sintético · sin medios'}]))
        page.route('**/api/studio/editor/ui-fixture', lambda route: route.fulfill(json=state))
        page.route('**/api/studio/editor/ui-fixture/render', lambda route: route.fulfill(json={'status':'idle'}))
        calls = []
        def command(route):
            data = route.request.post_data_json
            calls.append(data)
            assert data['revision'] == state['revision']
            state['revision'] += 1
            if data['operation'] == 'output':
                state['edit_decisions']['output'] = {'ratio':data['ratio'],'fps':data['fps'],'fit':'pad'}
            route.fulfill(json=state)
        page.route('**/api/studio/editor/ui-fixture/command', command)
        page.goto(staged_backlot_server + '/studio?project=ui-fixture#video')
        expect(page.locator('#edit-revision')).to_have_text('Revisión 0')
        expect(page.locator('.edit-workbench')).to_be_visible()
        assert page.locator('#preview-video').count() == 1
        expect(page.locator('#timeline-tracks')).to_be_visible()
        expect(page.locator('#inspector')).to_be_visible()
        assert page.locator('.edit-workbench').bounding_box()['width'] >= width - 280
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
        page.locator('#aspect-select').select_option('9:16')
        expect(page.locator('#edit-revision')).to_have_text('Revisión 1')
        assert calls == [{'operation':'output','revision':0,'ratio':'9:16','fps':24}]
        page.locator('#edit-save').click()
        expect(page.locator('#edit-revision')).to_have_text('Revisión 2')
        page.reload()
        expect(page.locator('#edit-revision')).to_have_text('Revisión 2')
        expect(page.locator('#aspect-select')).to_have_value('9:16')
        output = Path('tests/qa/output/studio-editor')
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output/f'workspace-{width}x{height}.png'), full_page=True)
        (output/f'workspace-{width}x{height}.json').write_text(json.dumps({
            'viewport':{'width':width,'height':height}, 'scope':'synthetic JSON UI/transport; no media or inference',
            'horizontal_overflow':page.evaluate('document.documentElement.scrollWidth > window.innerWidth + 1'),
            'commands':calls, 'page_errors':errors},ensure_ascii=False,indent=2), encoding='utf-8')
        assert not errors
        browser.close()


@pytest.mark.parametrize('width,height', [(1920,1080),(3440,1440)])
def test_existing_project_panel_resize_and_viewport_containment(staged_backlot_server, width, height):
    """Current Studio separators resize panels and persist per-browser layout locally."""
    import json
    from copy import deepcopy
    from pathlib import Path
    fixture=json.loads(Path('tests/fixtures/editor_existing_project_layout.json').read_text(encoding='utf-8'))
    state=deepcopy(fixture['state']);pid=fixture['project_id'];errors=[];writes=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page(viewport={'width':width,'height':height})
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('request',lambda request:writes.append(request.url) if request.method=='POST' else None)
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[{'project_id':pid,'title':fixture['title']}]))
        page.route('**/api/studio/editor/'+pid,lambda route:route.fulfill(json=state))
        page.route('**/api/studio/comfy-history/projects/'+pid,lambda route:route.fulfill(json={'reports':[]}))
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        workbench=page.locator('.edit-workbench')
        expect(workbench).to_be_visible()
        media=page.locator('#resize-media');inspector=page.locator('#resize-inspector');timeline=page.locator('#resize-timeline')
        for handle in (media,inspector,timeline):
            expect(handle).to_be_visible()
            assert handle.get_attribute('role')=='separator'
            assert handle.get_attribute('aria-valuenow') is not None
        def dimensions():
            return page.evaluate("""() => {
              const root=document.querySelector('.edit-workbench'),r=root.getBoundingClientRect();
              const rect=id=>{const x=document.querySelector(id).getBoundingClientRect();return {left:x.left,top:x.top,width:x.width,height:x.height,right:x.right,bottom:x.bottom}};
              return {root:{left:r.left,top:r.top,width:r.width,height:r.height,right:r.right,bottom:r.bottom},
                media:rect('.media-panel'),monitor:rect('.monitor-panel'),inspector:rect('.inspector-panel'),timeline:rect('.timeline-panel'),
                overflow:document.documentElement.scrollWidth>innerWidth};
            }""")
        before=dimensions()
        def drag(selector,dx,dy):
            box=page.locator(selector).bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
            page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+dx,y+dy,steps=4);page.mouse.up()
        drag('#resize-media',48,0)
        after_media=dimensions()
        assert after_media['media']['width']>before['media']['width']+20
        drag('#resize-inspector',-48,0)
        after_inspector=dimensions()
        assert after_inspector['inspector']['width']>after_media['inspector']['width']+20
        drag('#resize-timeline',0,-48)
        after_timeline=dimensions()
        assert after_timeline['timeline']['height']>after_inspector['timeline']['height']+20
        for value in (after_media,after_inspector,after_timeline):
            assert value['media']['left']>=value['root']['left']-1
            assert value['inspector']['right']<=value['root']['right']+1
            assert value['monitor']['width']>=360
            assert not value['overflow']
        saved=page.evaluate("localStorage.getItem('openmontage.studio.editor-layout.v1')")
        assert saved and json.loads(saved).keys()=={'media','inspector','timeline'}
        expected=after_timeline
        page.reload()
        expect(page.locator('#resize-timeline')).to_be_visible()
        restored=dimensions()
        for panel in ('media','monitor','inspector','timeline'):
            assert abs(restored[panel]['width']-expected[panel]['width'])<=2
            assert abs(restored[panel]['height']-expected[panel]['height'])<=2
        page.locator('#resize-media').focus();page.keyboard.press('ArrowRight')
        keyboard=dimensions()
        assert keyboard['media']['width']>restored['media']['width']
        assert page.evaluate("localStorage.getItem('unrelated-preference')") is None
        assert not writes and errors==[]
        browser.close()


def test_manual_editor_split_undo_redo_and_reopen_use_current_studio_contract(staged_backlot_server):
    """Exercise the current Studio timeline UI with synthetic API state; no media playback."""
    from copy import deepcopy
    import json
    from pathlib import Path

    fixture=json.loads(Path('tests/fixtures/editor_existing_project_layout.json').read_text(encoding='utf-8'))
    original=deepcopy(fixture['state'])
    state=deepcopy(original)
    pid=fixture['project_id']
    calls=[]
    split_snapshot=None
    project={'project_id':pid,'title':'Montaje de prueba','project_path':'QA/Montaje de prueba'}

    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page(viewport={'width':1920,'height':1080})
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/api/health',lambda route:route.fulfill(json={'ok':True,'app':'backlot'}))
        page.route('**/api/studio/identity',lambda route:route.fulfill(json={'restart_required':False,'resident':{'sha256':'a'*64},'disk':{'sha256':'a'*64}}))
        page.route('**/api/studio/bootstrap',lambda route:route.fulfill(json={'settings':{},'pipelines':[],'projects':[project]}))
        page.route('**/api/studio/storage',lambda route:route.fulfill(json={'active_projects_dir':'QA','available':True}))
        page.route('**/api/studio/editor/capabilities',lambda route:route.fulfill(json={'commands':['split','undo','redo','save']}))
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[project]))
        page.route('**/api/studio/editor/'+pid,lambda route:route.fulfill(json=state))
        page.route('**/api/studio/comfy-history/projects/'+pid,lambda route:route.fulfill(json={'reports':[]}))
        page.route('**/api/studio/editor/'+pid+'/text-to-video/availability',lambda route:route.fulfill(json={'available':False,'reason':'No generation in this UI fixture.'}))

        def command(route):
            nonlocal split_snapshot
            data=route.request.post_data_json
            calls.append(data)
            assert data['revision']==state['revision']
            operation=data['operation']
            if operation=='split':
                assert data['track']=='video'
                assert data['at']==pytest.approx(2.5)
                cuts=state['edit_decisions']['cuts']
                index=next(i for i,clip in enumerate(cuts) if clip['id']==data['id'])
                assert index==1
                clip=cuts[index]
                assert clip['in_seconds']==pytest.approx(10.5)
                assert clip['out_seconds']==pytest.approx(12)
                clip['out_seconds']=11
                cuts.insert(index+1,{**clip,'id':'split-part','in_seconds':11,'out_seconds':12})
                split_snapshot=deepcopy(state['edit_decisions'])
                state['undo']=[deepcopy(original['edit_decisions'])]
                state['redo']=[]
            elif operation=='undo':
                assert split_snapshot is not None
                state['edit_decisions']=deepcopy(original['edit_decisions'])
                state['undo']=[]
                state['redo']=[deepcopy(split_snapshot)]
            elif operation=='redo':
                assert split_snapshot is not None
                state['edit_decisions']=deepcopy(split_snapshot)
                state['undo']=[deepcopy(original['edit_decisions'])]
                state['redo']=[]
            elif operation=='save':
                assert len(state['edit_decisions']['cuts'])==3
            else:
                raise AssertionError(f'Unexpected editor operation: {operation}')
            state['revision']+=1
            state['edit_sha256']=str(state['revision']).zfill(64)
            route.fulfill(json=deepcopy(state))

        page.route('**/api/studio/editor/'+pid+'/command',command)
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        expect(page.locator('#edit-revision')).to_contain_text(str(original['revision']))
        video_clips=page.locator('#timeline-tracks .track-row').first.locator('.timeline-clip')
        expect(video_clips).to_have_count(2)
        video_clips.nth(1).click()
        page.locator('#playhead').fill('2.5')
        page.locator('#clip-split').click()
        expect(page.locator('#timeline-tracks .track-row').first.locator('.timeline-clip')).to_have_count(3)
        expect(page.locator('#edit-undo')).to_be_enabled()
        page.locator('#edit-undo').click()
        expect(page.locator('#timeline-tracks .track-row').first.locator('.timeline-clip')).to_have_count(2)
        expect(page.locator('#edit-redo')).to_be_enabled()
        page.locator('#edit-redo').click()
        expect(page.locator('#timeline-tracks .track-row').first.locator('.timeline-clip')).to_have_count(3)
        page.locator('#edit-save').click()
        expect(page.locator('#edit-revision')).to_contain_text(str(original['revision']+4))
        page.reload()
        expect(page.locator('#edit-revision')).to_contain_text(str(original['revision']+4))
        expect(page.locator('#timeline-tracks .track-row').first.locator('.timeline-clip')).to_have_count(3)
        assert [call['operation'] for call in calls]==['split','undo','redo','save']
        assert not errors
        browser.close()

@pytest.mark.parametrize('width,height',[(1920,1080),(3440,1440)])
def test_timeline_includes_audio_tail_in_current_studio_layout(staged_backlot_server,width,height):
    """Current Studio DOM shows complete video/audio/subtitle tracks and their shared duration."""
    from copy import deepcopy
    import json
    from pathlib import Path

    fixture=json.loads(Path('tests/fixtures/editor_existing_project_layout.json').read_text(encoding='utf-8'))
    state=deepcopy(fixture['state'])
    pid=fixture['project_id']
    edl=state['edit_decisions']
    edl['cuts'][0].update(in_seconds=0,out_seconds=30)
    edl['cuts'][1].update(in_seconds=40,out_seconds=70)
    edl['audio_tracks'][0].update(start_seconds=62,in_seconds=0,out_seconds=4,speed=1)
    project={'project_id':pid,'title':'Long JSON timeline; no CI media'}

    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page(viewport={'width':width,'height':height})
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/api/health',lambda route:route.fulfill(json={'ok':True,'app':'backlot'}))
        page.route('**/api/studio/identity',lambda route:route.fulfill(json={'restart_required':False,'resident':{'sha256':'a'*64},'disk':{'sha256':'a'*64}}))
        page.route('**/api/studio/bootstrap',lambda route:route.fulfill(json={'settings':{},'pipelines':[],'projects':[project]}))
        page.route('**/api/studio/storage',lambda route:route.fulfill(json={'active_projects_dir':'QA','available':True}))
        page.route('**/api/studio/editor/capabilities',lambda route:route.fulfill(json={'commands':['split','undo','redo','save']}))
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[project]))
        page.route('**/api/studio/editor/'+pid,lambda route:route.fulfill(json=state))
        page.route('**/api/studio/comfy-history/projects/'+pid,lambda route:route.fulfill(json={'reports':[]}))
        page.route('**/api/studio/editor/'+pid+'/text-to-video/availability',lambda route:route.fulfill(json={'available':False,'reason':'Synthetic browser fixture.'}))
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        expect(page.locator('#edit-revision')).to_contain_text(str(state['revision']))
        expect(page.locator('#timeline-duration')).to_contain_text('66.00 s')
        rows=page.locator('#timeline-tracks .track-row')
        expect(rows).to_have_count(3)
        expect(rows.nth(0).locator('.track-name')).to_have_text('Vídeo')
        expect(rows.nth(1).locator('.track-name')).to_have_text('Audio')
        expect(rows.nth(2).locator('.track-name')).to_have_text('Subtítulos')
        position=page.get_by_role('spinbutton',name='Posición del cabezal en segundos')
        expect(position).to_be_visible()
        position.fill('66')
        output=Path('tests/qa/output/studio-editor')
        output.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(output/f'timeline-audio-tail-{width}x{height}.png'),full_page=True)
        assert errors==[]
        browser.close()


def test_render_cancel_button_sends_attempt_and_allows_new_attempt(staged_backlot_server):
    """Current Studio cancellation UI; synthetic EDL and intercepted transport only."""
    import json
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page(viewport={'width':1920,'height':1080});errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        pid='render-cancel-fixture'
        state={'revision':0,'edit_sha256':'a'*64,'render_sha256':'a'*64,'undo':[],'redo':[],'events':[],
          'edit_decisions':{'version':'1.0','render_runtime':'ffmpeg','cuts':[{
            'id':'clip-1','source':'assets/clip.mp4','source_id':'source-1','in_seconds':0,'out_seconds':4,
            'speed':1,'muted':False,'gain':1,'fade_in':0,'fade_out':0,'start_seconds':0}],
            'audio_tracks':[],'cues':[],'sources':{'source-1':{'path':'assets/clip.mp4','original_name':'clip.mp4',
            'kind':'video','duration':4,'audio':False,'bytes':1,'mtime_ns':1,'sha256':'c'*64}},
            'output':{'ratio':'16:9','fps':24,'fit':'pad'},'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
        job={'status':'idle'};starts=[];cancels=[]
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[{'project_id':pid,'title':'Fixture de cancelación; sin medios'}]))
        page.route('**/api/studio/editor/'+pid,lambda route:route.fulfill(json=state))
        def render(route):
            if route.request.method=='POST':
                starts.append(route.request.post_data_json)
                attempt=f'owned-attempt-{len(starts)}';job.update(status='running',attempt=attempt,preview=True)
                route.fulfill(json=dict(job));return
            route.fulfill(json=dict(job))
        page.route('**/api/studio/editor/'+pid+'/render',render)
        def cancel(route):
            payload=route.request.post_data_json;cancels.append(payload)
            assert payload=={'attempt':job['attempt']}
            if len(cancels)==1:
                route.abort()
                return
            job.update(status='cancelling');route.fulfill(json=dict(job))
            job.update(status='cancelled',process_stopped=True)
        page.route('**/api/studio/editor/'+pid+'/render/cancel',cancel)
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        page.locator('#preview-refresh').click()
        expect(page.locator('#edit-render-cancel')).to_be_visible()
        page.reload()
        expect(page.locator('#edit-render-cancel')).to_be_visible()
        assert starts==[{'revision':0,'preview':True}]
        expect(page.locator('#preview-refresh')).to_be_disabled()
        expect(page.locator('#edit-export')).to_be_disabled()
        page.locator('#edit-render-cancel').click()
        expect(page.locator('#preview-status')).to_contain_text('ya puedes reintentar la cancelación')
        expect(page.locator('#edit-render-cancel')).to_be_enabled()
        assert starts==[{'revision':0,'preview':True}]
        page.locator('#edit-render-cancel').click()
        expect(page.locator('#preview-status')).to_contain_text('cancelled')
        expect(page.locator('#edit-render-cancel')).to_be_hidden()
        expect(page.locator('#preview-refresh')).to_be_enabled()
        expect(page.locator('#edit-export')).to_be_enabled()
        page.locator('#preview-refresh').click()
        expect(page.locator('#edit-render-cancel')).to_be_visible()
        page.locator('#edit-render-cancel').click()
        expect(page.locator('#preview-status')).to_contain_text('cancelled')
        assert starts==[{'revision':0,'preview':True},{'revision':0,'preview':True}]
        assert cancels==[{'attempt':'owned-attempt-1'},{'attempt':'owned-attempt-1'},{'attempt':'owned-attempt-2'}]
        assert not errors
        browser.close()

def test_audio_processing_controls_use_shared_command_and_reopen(staged_backlot_server):
    """Current inspector sends bounded processing through shared project command."""
    import copy
    import json
    pid='audio-processing-fixture'
    state={'revision':0,'edit_sha256':'a'*64,'render_sha256':None,'undo':[],'redo':[],'events':[],
      'edit_decisions':{'version':'1.0','render_runtime':'ffmpeg','cuts':[{
        'id':'clip-1','source':'assets/synthetic.mp4','source_id':'source-1','kind':'video',
        'in_seconds':0,'out_seconds':4,'speed':1,'muted':False,'gain':1,'fade_in':0,'fade_out':0,
        'start_seconds':0}], 'audio_tracks':[],'layers':[],'titles':[],'cues':[],
        'sources':{'source-1':{'path':'assets/synthetic.mp4','original_name':'Synthetic clip',
          'kind':'video','duration':4,'audio':True,'bytes':1,'mtime_ns':1,'sha256':'c'*64}},
        'output':{'ratio':'16:9','fps':24,'fit':'pad'},
        'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
    calls=[];undo=[];redo=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page(viewport={'width':1920,'height':1080});errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/api/studio/identity',lambda r:r.fulfill(json={'restart_required':False,'resident':{'sha256':'a'*64},'disk':{'sha256':'a'*64}}))
        page.route('**/api/studio/editor/capabilities',lambda r:r.fulfill(json={'commands':['audio_processing']}))
        page.route('**/api/studio/editor/projects',lambda r:r.fulfill(json=[{'project_id':pid,'title':'Audio sintético'}]))
        page.route('**/api/studio/editor/'+pid,lambda r:r.fulfill(json=state))
        page.route('**/api/studio/editor/'+pid+'/render',lambda r:r.fulfill(json={'status':'idle'}))
        def command(route):
            data=route.request.post_data_json;calls.append(data)
            if data['operation']=='audio_processing':
                previous=copy.deepcopy(state['edit_decisions']);undo.append(previous);state['undo'].append(previous);redo.clear();state['redo'].clear()
                state['edit_decisions']['cuts'][0]['audio_processing']=data['processing']
            elif data['operation']=='undo':
                next_value=copy.deepcopy(state['edit_decisions']);redo.append(next_value);state['redo'].append(next_value)
                undo.pop();state['edit_decisions']=state['undo'].pop()
            elif data['operation']=='redo':
                previous=copy.deepcopy(state['edit_decisions']);undo.append(previous);state['undo'].append(previous)
                redo.pop();state['edit_decisions']=state['redo'].pop()
            state['revision']+=1;route.fulfill(json=state)
        page.route('**/api/studio/editor/'+pid+'/command',command)
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        page.locator('.timeline-clip').first.click()
        panel=page.locator('#inspector .audio-processing-panel')
        expect(panel).to_be_visible();panel.locator('summary').click()
        form=page.locator('#edit-audio-processing')
        form.locator('[name=bass_db]').fill('6')
        form.locator('[name=compressor_enabled]').check()
        form.locator('[name=threshold_db]').fill('-20')
        form.locator('[name=ratio]').fill('4')
        form.locator('[name=bypass]').check()
        form.locator('[type=submit]').click()
        expect(page.locator('#edit-audio-processing')).to_have_count(1)
        assert calls[-1]['operation']=='audio_processing'
        assert calls[-1]['id']=='clip-1' and calls[-1]['track']=='video'
        assert state['edit_decisions']['cuts'][0]['audio_processing']=={
          'bypass':True,'eq':{'bass_db':6,'mid_db':0,'treble_db':0},
          'compressor':{'enabled':True,'threshold_db':-20,'ratio':4,'attack_ms':20,'release_ms':250}}
        page.reload();page.locator('.timeline-clip').first.click()
        panel=page.locator('#inspector .audio-processing-panel')
        expect(panel).to_have_attribute('open','')
        form=page.locator('#edit-audio-processing')
        expect(form.locator('[name=bass_db]')).to_have_value('6')
        expect(form.locator('[name=bypass]')).to_be_checked()
        page.locator('#edit-undo').click()
        expect(page.locator('#inspector .audio-processing-panel')).to_be_visible()
        assert 'audio_processing' not in state['edit_decisions']['cuts'][0]
        page.locator('#edit-redo').click()
        assert state['edit_decisions']['cuts'][0]['audio_processing']['bypass'] is True
        assert [call['operation'] for call in calls]==['audio_processing','undo','redo']
        assert not errors
        browser.close()


def test_sports_query_clears_previous_result_and_preserves_unknowns(staged_backlot_server):
    schema={
        'coverage_note':'Solo UEFA',
        'competitions':['champions'],
        'parameters':{'properties':{
            'edition':{'type':'integer','minimum':1955},
            'player_id':{'type':'string'},
            'metrics':{'type':'array'},
            'phase':{'type':'string','enum':['TOURNAMENT','ALL']},
        }},
        'actions':[
            {'name':'compare_players','fields':['competition'],'required':['competition']},
            {'name':'player','fields':['competition','edition','player_id','metrics','phase'],
             'required':['competition','edition','player_id','metrics'],'defaults':{'phase':'TOURNAMENT'}},
            {'name':'definitions','fields':['competition'],'required':['competition']},
        ],
    }
    calls=[]
    def query(route):
        calls.append(route.request.post_data_json)
        route.fulfill(json={
            'success':len(calls)==1,
            'data':{
                'fuente':'UEFA',
                'registros':[{
                    'nombre':'<img src=x onerror=alert(1)>',
                    'fixture_stat':'fresh-result','goals':0,'assists':None,
                }],
            } if len(calls)==1 else None,
            'error':'Fuente temporalmente no disponible',
            'note':'Consulta de fixture sintético',
        })
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page();errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/api/studio/bootstrap',lambda route:route.fulfill(json={
            'settings':{'ollama_url':'http://127.0.0.1:11434','comfyui_url':'http://127.0.0.1:8188',
                        'model':'fixture','resource_roots':[]},'pipelines':[],'projects':[],
        }))
        page.route('**/api/studio/football/schema',lambda route:route.fulfill(json=schema))
        page.route('**/api/studio/football/query',query)
        page.goto(staged_backlot_server+'/studio#sports')
        expect(page.locator('#sports-action')).to_have_value('compare_players')
        page.locator('#sports-form button[type="submit"]').click()
        page.wait_for_function('document.querySelector("#sports-results").textContent.includes("fresh-result")')
        result=page.locator('#sports-results')
        assert result.get_by_text('goals: 0',exact=False).count()==1
        assert result.get_by_text('assists: desconocido',exact=False).count()==1
        assert result.locator('img').count()==0
        expect(page.locator('#sports-copy')).to_be_enabled()
        page.locator('#sports-form button[type="submit"]').click()
        expect(result).to_contain_text('Fuente temporalmente no disponible')
        assert 'fresh-result' not in result.inner_text()
        expect(page.locator('#sports-copy')).to_be_disabled()
        assert calls==[
            {'competition':'champions','action':'compare_players'},
            {'competition':'champions','action':'compare_players'},
        ]
        page.locator('#sports-action').select_option('player')
        page.locator('#sports-fields [name="edition"]').fill('2027')
        page.locator('#sports-fields [name="player_id"]').fill('12345')
        page.locator('#sports-fields [name="metrics"]').fill('goals, assists')
        page.locator('#sports-fields [name="phase"]').select_option('ALL')
        page.locator('#sports-form button[type="submit"]').click()
        expect(result).to_contain_text('Fuente temporalmente no disponible')
        assert calls[-1]=={
            'competition':'champions','action':'player','edition':2027,
            'player_id':'12345','metrics':['goals','assists'],'phase':'ALL',
        }
        page.locator('#sports-action').select_option('definitions')
        assert page.locator('#sports-fields [name]').count()==0
        assert errors==[]
        browser.close()

def test_football_definition_picker_uses_entity_and_competition_scope(staged_backlot_server):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page();errors=[];calls=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/api/studio/bootstrap',lambda route:route.fulfill(json={
            'settings':{'ollama_url':'http://127.0.0.1:11434','comfyui_url':'http://127.0.0.1:8188',
                        'model':'fixture','resource_roots':[]},'pipelines':[],'projects':[]}))
        schema={'coverage_note':'Solo UEFA','competitions':['champions','europa'],
            'parameters':{'entity':{'type':'string'},'metrics':{'type':'array'}},
            'actions':[{'name':'definitions','fields':['competition'],'required':['competition']},
                {'name':'ranking','fields':['competition','entity','metrics'],'required':['competition','entity','metrics'],
                 'choices':{'entity':['player','team']}}]}
        page.route('**/api/studio/football/schema',lambda route:route.fulfill(json=schema))
        def query(route):
            calls.append(route.request.post_data_json)
            route.fulfill(json={'success':True,'note':'Fixture metadata','data':{
                'definiciones':[{'name':'goals','actors':['PLAYER']},{'name':'possession','actors':['TEAM']}]}})
        page.route('**/api/studio/football/query',query)
        page.goto(staged_backlot_server+'/studio#sports')
        expect(page.locator('#sports-action')).to_have_value('definitions')
        page.locator('#sports-form button[type="submit"]').click()
        expect(page.locator('#sports-results')).to_contain_text('Fixture metadata')
        assert calls==[{'competition':'champions','action':'definitions'}]
        page.locator('#sports-action').select_option('ranking')
        picker=page.get_by_role('combobox',name='Métrica de las definiciones oficiales',exact=True)
        assert picker.locator('option[value=goals]').count()==1
        assert picker.locator('option[value=possession]').count()==0
        page.get_by_role('button',name='Añadir métrica elegida',exact=True).click()
        page.get_by_role('button',name='Añadir métrica elegida',exact=True).click()
        metrics=page.locator('#sports-fields [name="metrics"]')
        assert metrics.input_value()=='goals'
        page.locator('#sports-fields [name="entity"]').select_option('team')
        assert metrics.input_value()==''
        assert picker.locator('option[value=possession]').count()==1
        assert picker.locator('option[value=goals]').count()==0
        page.locator('#sports-competition').select_option('europa')
        assert page.locator('#sports-definition-picker').is_hidden()
        assert calls==[{'competition':'champions','action':'definitions'}]
        assert errors==[]
        browser.close()

def test_official_id_followup_prepares_form_without_new_query(staged_backlot_server):
    """A reviewed UEFA follow-up fills the redesigned Comparativas form only."""
    schema={'coverage_note':'Solo UEFA','competitions':['champions'],
      'parameters':{'edition':{'type':'integer'},'player_id':{'type':'string'},'metrics':{'type':'array'}},
      'actions':[{'name':'compare_players','fields':['competition'],'required':['competition']},
        {'name':'player','fields':['competition','edition','player_id','metrics'],
         'required':['competition','edition','player_id','metrics']}]}
    calls=[]
    def query(route):
        calls.append(route.request.post_data_json)
        route.fulfill(json={'success':True,'note':'Fixture sintético','data':{
          'fuente':'UEFA','registros':[{'id':'123','nombre':'Fixture player'}]},
          'followups':[{'label':'Preparar jugador de prueba','query':{
            'action':'player','competition':'champions','edition':2027,
            'player_id':'123','metrics':['goals']}}]})
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page();errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/api/studio/bootstrap',lambda route:route.fulfill(json={
            'settings':{'ollama_url':'http://127.0.0.1:11434','comfyui_url':'http://127.0.0.1:8188',
                        'model':'fixture','resource_roots':[]},'pipelines':[],'projects':[]}))
        page.route('**/api/studio/football/schema',lambda route:route.fulfill(json=schema))
        page.route('**/api/studio/football/query',query)
        page.goto(staged_backlot_server+'/studio#sports')
        expect(page.locator('#sports-action')).to_have_value('compare_players')
        page.locator('#sports-form button[type="submit"]').click()
        page.get_by_role('button',name='Preparar jugador de prueba',exact=True).click()
        assert page.locator('#sports-action').input_value()=='player'
        assert page.locator('#sports-fields [name="player_id"]').input_value()=='123'
        assert page.locator('#sports-fields [name="edition"]').input_value()=='2027'
        assert page.locator('#sports-fields [name="metrics"]').input_value()=='goals'
        assert len(calls)==1
        assert calls[0]['action']=='compare_players'
        assert calls[0]['competition']=='champions'
        assert not errors
        browser.close()


@pytest.mark.parametrize('width', [375, 768, 1024, 1440])
def test_studio_editor_chrome_responsive_controls_and_icons(staged_backlot_server, width):
    """Computed responsive contract for the current Studio navigation; not visual approval."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page = browser.new_page(viewport={'width': width, 'height': 900})
        page.goto(staged_backlot_server + '/studio', wait_until='domcontentloaded')
        nav = page.locator('#main-nav')
        expect(nav).to_be_visible()
        data = page.evaluate("""() => {
          const nav = document.querySelector('#main-nav');
          const buttons = [...nav.querySelectorAll('button.nav-item')];
          const rect = nav.getBoundingClientRect();
          return {
            navLeft: rect.left,
            navRight: rect.right,
            navClientWidth: nav.clientWidth,
            navScrollWidth: nav.scrollWidth,
            pageScrollWidth: document.documentElement.scrollWidth,
            buttons: buttons.map(button => {
              const b = button.getBoundingClientRect();
              const icon = button.querySelector('svg');
              const i = icon && icon.getBoundingClientRect();
              const label = button.querySelector('span');
              const style = getComputedStyle(label || button);
              return {
                height: b.height,
                fontSize: parseFloat(style.fontSize),
                alignItems: getComputedStyle(button).alignItems,
                iconCentered: !i || Math.abs((i.top + i.height / 2) - (b.top + b.height / 2)) <= 1
              };
            })
          };
        }""")
        assert data['navLeft'] >= 0
        assert data['navRight'] <= width + 1
        assert data['pageScrollWidth'] <= width + 1
        assert data['buttons'] and len(data['buttons']) >= 8
        assert all(button['alignItems'] == 'center' and button['iconCentered'] for button in data['buttons'])
        if width <= 680:
            assert data['navScrollWidth'] >= data['navClientWidth']
            assert all(button['height'] >= 32 and button['fontSize'] >= 12 for button in data['buttons'])
        browser.close()


def test_pending_agent_approval_ignores_duplicate_click(staged_backlot_server):
    """A forced duplicate event cannot submit a second approval while pending."""
    import time
    calls=[]
    def delayed_approval(route):
        calls.append(route.request.method)
        time.sleep(.25)
        route.fulfill(json={'started':True,'project_id':'gate-idea'})
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        # Isolate identity and project state; exercise the current agent drawer
        # without depending on a real job or the production API.
        page.route('**/api/studio/identity',lambda route:route.fulfill(json={'restart_required':False}))
        page.route('**/api/studio/projects/gate-idea',lambda route:route.fulfill(json={
            'request':{'title':'Synthetic approval fixture'},
            'job':{'status':'awaiting_human','message':'Review fixture','events':[]},
            'active':False,
            'stages':[{'name':'Review fixture','status':'awaiting_human'}],
            'artifacts':[],'outputs':[],'board_url':'/fixture',
            'reference_video_url':'','channel_research':None,'channel_performance':None,
        }))
        page.route('**/api/studio/projects/gate-idea/approve',delayed_approval)
        page.goto(staged_backlot_server+'/studio?project=gate-idea')
        page.locator('#agent-toggle').click()
        expect(page.locator('#agent-drawer')).to_be_visible()
        approval=page.locator('#agent-approve')
        expect(approval).to_be_visible()
        approval.evaluate("el=>{el.click();el.dispatchEvent(new MouseEvent('click',{bubbles:true}));}")
        page.wait_for_timeout(700)
        assert calls==['POST']
        expect(page.locator('#agent-action-result')).to_contain_text('Aprobación registrada')
        browser.close()

def test_agent_activity_keeps_last_snapshot_during_temporary_read_failure(staged_backlot_server):
    """The user-facing drawer retains its last read and recovers on its next poll."""
    from copy import deepcopy
    pid = 'agent-ui-fixture'
    edit = {'revision':0,'undo':[],'redo':[],'events':[],'edit_decisions':{
        'version':'1.0','render_runtime':'ffmpeg','cuts':[],'audio_tracks':[],'cues':[],'sources':{},
        'output':{'ratio':'16:9','fps':24,'fit':'pad'},
        'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
    project = {'active':True,'production_pipeline_available':True,
        'job':{'status':'running','events':[{'kind':'stage','message':'Lectura inicial disponible','at':'2026-11-28T00:00:00Z'}]},
        'stages':[{'name':'Guion','status':'in_progress'}],'artifacts':[],'outputs':[]}
    reads=[]; writes=[]; recovery={'enabled':False}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page(viewport={'width':1280,'height':800})
        # The editor module keeps loadAgentActivity private. Accelerate only its
        # five-second poll and exercise the same drawer toggle users activate.
        page.add_init_script("""(() => {
          const native = window.setInterval.bind(window);
          window.setInterval = (callback, delay, ...args) =>
            native(callback, delay === 5000 ? 100 : delay, ...args);
        })();""")
        page.on('request',lambda request:writes.append(request.url) if request.method=='POST' else None)
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[{'project_id':pid,'title':'Agent panel JSON fixture'}]))
        page.route('**/api/studio/editor/'+pid,lambda route:route.fulfill(json=edit))
        def project_state(route):
            assert route.request.method=='GET'
            reads.append(route.request.method)
            if len(reads)>=2 and not recovery['enabled']:
                route.abort('failed')
                return
            result=deepcopy(project)
            if recovery['enabled']:
                result['job']['events']=[{'kind':'stage','message':'Lectura recuperada','at':'2026-11-28T00:00:05Z'}]
            route.fulfill(json=result)
        page.route('**/api/studio/projects/'+pid,project_state)
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        page.locator('#agent-toggle').click()
        expect(page.locator('#events')).to_contain_text('Lectura inicial disponible')
        expect(page.locator('#agent-status')).to_contain_text('Conexión temporalmente no disponible',timeout=3000)
        expect(page.locator('#events')).to_contain_text('Lectura inicial disponible')
        recovery['enabled']=True
        expect(page.locator('#events')).to_contain_text('Lectura recuperada',timeout=3000)
        assert len(reads)>=3
        assert writes==[]
        browser.close()


def test_sports_followup_prepares_form_without_sending_second_query(staged_backlot_server):
    """A returned follow-up fills the new Comparativas form; the user submits it."""
    schema={'coverage_note':'Solo UEFA','competitions':['champions'],
      'parameters':{'edition':{'type':'integer'},'player_id':{'type':'string'},'metrics':{'type':'array'}},
      'actions':[{'name':'definitions','fields':['competition'],'required':['competition']},
        {'name':'player','fields':['competition','edition','player_id','metrics'],
         'required':['competition','edition','player_id','metrics']}]}
    calls=[]
    def query(route):
        calls.append(route.request.post_data_json)
        route.fulfill(json={'success':True,'note':'Fixture sintético','data':{
          'fuente':'UEFA','registros':[{'nombre':'Jugador de prueba'}]},
          'followups':[{'label':'Preparar jugador de prueba','query':{
            'action':'player','competition':'champions','edition':2027,
            'player_id':'12345','metrics':['goals']}}]})
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        page.route('**/api/studio/football/schema',lambda route:route.fulfill(json=schema))
        page.route('**/api/studio/football/query',query)
        page.goto(staged_backlot_server+'/studio#sports')
        page.locator('#main-nav [data-module="sports"]').click()
        expect(page.locator('#sports-competition option')).to_have_count(1)
        page.locator('#sports-form button[type="submit"]').click()
        page.get_by_role('button',name='Preparar jugador de prueba').click()
        expect(page.locator('#sports-action')).to_have_value('player')
        expect(page.locator('#sports-fields [name="edition"]')).to_have_value('2027')
        expect(page.locator('#sports-fields [name="player_id"]')).to_have_value('12345')
        expect(page.locator('#sports-fields [name="metrics"]')).to_have_value('goals')
        assert calls==[{'competition':'champions','action':'definitions'}]
        browser.close()


def test_sports_failed_query_clears_previous_result_and_disables_copy(staged_backlot_server):
    """A failed later lookup cannot leave an older report available to copy."""
    calls=[]
    def query(route):
        calls.append(route.request.post_data_json)
        if len(calls)==1:
            route.fulfill(json={'success':True,'data':{'fuente':'UEFA','fixture':'resultado anterior'}})
        else:
            route.fulfill(status=503,json={'detail':'Fuente temporalmente no disponible'})
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        schema={'competitions':['champions'],'parameters':{},
          'actions':[{'name':'definitions','fields':['competition'],'required':['competition']}]}
        page.route('**/api/studio/football/schema',lambda route:route.fulfill(json=schema))
        page.route('**/api/studio/football/query',query)
        page.goto(staged_backlot_server+'/studio#sports')
        page.locator('#main-nav [data-module="sports"]').click()
        page.locator('#sports-form button[type="submit"]').click()
        expect(page.locator('#sports-results')).to_contain_text('resultado anterior')
        expect(page.locator('#sports-copy')).to_be_enabled()
        page.locator('#sports-form button[type="submit"]').click()
        expect(page.locator('#sports-results')).to_contain_text('Fuente temporalmente no disponible')
        expect(page.locator('#sports-results')).not_to_contain_text('resultado anterior')
        expect(page.locator('#sports-copy')).to_be_disabled()
        assert calls==[{'competition':'champions','action':'definitions'}]*2
        browser.close()


def test_wan_text_to_video_stays_disabled_until_backend_identity_matches(staged_backlot_server):
    """An old resident backend must not trigger preflight or expose the prompt."""
    pid='qa-t2v-stale-backend'
    identity={'restart_required':True,'resident':{'sha256':'a'*64},'disk':{'sha256':'b'*64}}
    edit={'revision':0,'undo':[],'redo':[],'events':[],'edit_decisions':{
        'version':'1.0','render_runtime':'ffmpeg','cuts':[],'audio_tracks':[],'cues':[],'sources':{},
        'output':{'ratio':'16:9','fps':24,'fit':'pad'},
        'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
    preflight=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        page.route('**/api/studio/identity',lambda route:route.fulfill(json=identity))
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[{'project_id':pid,'title':'QA T2V · identidad antigua'}]))
        page.route('**/api/studio/editor/'+pid,lambda route:route.fulfill(json=edit))
        page.route('**/api/studio/editor/'+pid+'/text-to-video/availability',
                   lambda route:(preflight.append(route.request.url),route.fulfill(json={'available':True})))
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        expect(page.locator('#mode-text-to-video')).to_be_disabled()
        expect(page.locator('#text-to-video-prompt')).to_be_disabled()
        expect(page.locator('#text-to-video-status')).to_contain_text('necesita activación')
        assert preflight==[]
        browser.close()


def test_wan_text_to_video_receipt_preview_and_add_use_project_scoped_api(staged_backlot_server):
    """Synthetic UI/API transport only; it does not contact ComfyUI or infer."""
    pid='qa-t2v-ui-flow'
    identity={'restart_required':False,'resident':{'sha256':'a'*64},'disk':{'sha256':'a'*64}}
    edit={'revision':0,'undo':[],'redo':[],'events':[],'workspace':{'project_path':'/projects/qa-t2v-ui-flow'},
        'edit_decisions':{'version':'1.0','render_runtime':'ffmpeg','cuts':[],'audio_tracks':[],'cues':[],'sources':{},
        'output':{'ratio':'16:9','fps':24,'fit':'pad'},
        'subtitle_style':{'size':32,'position':'bottom','mode':'soft'}}}
    posts=[]
    added=[]
    def video_url(request_id):
        return f'/api/studio/editor/{pid}/text-to-video/requests/{request_id}/video'
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        page.on('pageerror',lambda error:pytest.fail(f'Error de página: {error}'))
        page.route('**/api/studio/identity',lambda route:route.fulfill(json=identity))
        page.route('**/api/studio/editor/projects',lambda route:route.fulfill(json=[{'project_id':pid,'title':'QA T2V sintético'}]))
        page.route('**/api/studio/editor/'+pid,lambda route:route.fulfill(json=edit))
        page.route('**/api/studio/editor/'+pid+'/render',lambda route:route.fulfill(json={'status':'idle'}))
        page.route('**/api/studio/comfy-history/projects/'+pid,lambda route:route.fulfill(json={'reports':[]}))
        page.route('**/api/studio/editor/'+pid+'/text-to-video/availability',
                   lambda route:route.fulfill(json={'available':True,'profile':'wan22-14b-t2v-4step',
                       'workflow':'wan22-t2v-4step.json','required_models':6}))
        def list_results(route):
            if not posts:
                route.fulfill(json=[])
                return
            request_id=posts[0]['request_id']
            route.fulfill(json=[{'request_id':request_id,'label':'Vídeo generado · Wan 2.2',
                'model':'Wan 2.2 fixture','bytes':1234,'completed_at':'2026-11-28T12:00:00Z',
                'video_url':video_url(request_id)}])
        page.route('**/api/studio/editor/'+pid+'/text-to-video/results',list_results)
        def submit(route):
            data=route.request.post_data_json
            posts.append(data)
            route.fulfill(status=202,json={'request_id':data['request_id'],'state':'queued'})
        page.route('**/api/studio/editor/'+pid+'/text-to-video',submit)
        def status(route):
            request_id=route.request.url.rsplit('/',1)[-1]
            route.fulfill(json={'request_id':request_id,'project_id':pid,'state':'completed',
                'profile':'wan22-14b-t2v-4step','completed_at':'2026-11-28T12:00:00Z',
                'video_url':video_url(request_id),'bytes':1234,'model':'Wan 2.2 fixture'})
        page.route('**/api/studio/editor/'+pid+'/text-to-video/requests/*',status)
        page.route('**/api/studio/editor/'+pid+'/text-to-video/requests/*/video',
                   lambda route:route.fulfill(status=204,content_type='video/mp4',body=b''))
        def add(route):
            added.append(route.request.post_data_json)
            request_id=route.request.url.split('/requests/',1)[1].rsplit('/add',1)[0]
            after=dict(edit)
            after['revision']=1
            after['edit_decisions']=dict(edit['edit_decisions'])
            after['edit_decisions']['sources']={'generated-source':{
                'path':f'medios_generados/wan-t2v-{request_id}.mp4','kind':'video','duration':2,
                'origin':'wan_t2v_receipt','original_name':'Vídeo generado · Wan 2.2'}}
            route.fulfill(json={'source_id':'generated-source','clip_id':'clip-1','edit':after})
        page.route('**/api/studio/editor/'+pid+'/text-to-video/requests/*/add',add)
        page.goto(staged_backlot_server+'/studio?project='+pid+'#video')
        expect(page.locator('#mode-text-to-video')).to_be_enabled()
        expect(page.locator('#text-to-video-mode-status')).to_have_text('Wan 2.2 local · disponible')
        page.locator('#mode-text-to-video').click()
        prompt='Nubes sintéticas sobre un paisaje geométrico'
        page.locator('#text-to-video-prompt').fill(prompt)
        page.locator('#text-to-video-submit').click()
        expect(page.locator('#text-to-video-status')).to_contain_text('Vídeo listo',timeout=5000)
        expect(page.locator('#text-to-video-results')).to_contain_text('Wan 2.2')
        assert len(posts)==1
        assert posts[0]['prompt']==prompt
        request_id=posts[0]['request_id']
        assert len(request_id)==32 and all(char in '0123456789abcdef' for char in request_id)
        page.locator('#text-to-video-results').get_by_role('button',name='Vista previa').click()
        expect(page.locator('#preview-video')).to_have_attribute('src',video_url(request_id))
        page.locator('#text-to-video-results').get_by_role('button',name='Añadir a la línea de tiempo').click()
        expect(page.locator('#edit-revision')).to_have_text('Revisión 1')
        assert added==[{'revision':0}]
        browser.close()

def test_agent_project_context_and_uncertain_clarification_retry_are_idempotent(staged_backlot_server):
    """Synthetic browser transport; one lost response must not duplicate a note."""
    import json
    from pathlib import Path
    from urllib.parse import urlparse
    fixture=json.loads(Path('tests/fixtures/editor_existing_project_layout.json').read_text(encoding='utf-8'))
    pid=fixture['project_id'];editor_state=fixture['state'];clarifications=[];posts=[]
    request={'title':'QA context fixture','brief':'No cortar la negación <script>alert(1)</script>.','language':'es','pipeline':'fixture'}
    project={'request':request,'job':{'status':'ready','events':[]},'stages':[],
             'active':False,'production_pipeline_available':True}
    identity={'schema_version':1,'api_protocol':1,'restart_required':False,
              'resident':{'sha256':'a'*64},'disk':{'sha256':'a'*64}}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        page.on('pageerror',lambda error:pytest.fail(f'JavaScript error: {error}'))
        def api(route):
            path=urlparse(route.request.url).path;method=route.request.method
            if path.endswith('/api/health'):route.fulfill(json={'ok':True,'app':'backlot'});return
            if path.endswith('/api/studio/identity'):route.fulfill(json=identity);return
            if path.endswith('/api/studio/bootstrap'):route.fulfill(json={'projects':[{'project_id':pid,'title':request['title']}],'settings':{}});return
            if path.endswith('/api/studio/storage'):route.fulfill(json={'active_projects_dir':'/fixture','configured_projects_dir':'/fixture','available':True});return
            if path.endswith('/api/studio/editor/capabilities'):route.fulfill(json={'commands':[]});return
            if path.endswith('/api/studio/editor/projects'):route.fulfill(json=[{'project_id':pid,'title':request['title']}]);return
            if path==f'/api/studio/editor/{pid}':route.fulfill(json=editor_state);return
            if path==f'/api/studio/comfy-history/projects/{pid}':route.fulfill(json={'reports':[]});return
            if path==f'/api/studio/projects/{pid}':route.fulfill(json=project);return
            if path==f'/api/studio/clarifications/{pid}' and method=='GET':
                route.fulfill(json={'clarifications':list(clarifications),'active':False});return
            if path==f'/api/studio/clarifications/{pid}' and method=='POST':
                payload=route.request.post_data_json;posts.append(payload)
                existing=next((item for item in clarifications if item['request_id']==payload['request_id']),None)
                if not posts[:-1]:
                    clarifications.append({'request_id':payload['request_id'],'message':payload['message'],'at':'2026-11-28T12:00:00Z'})
                    route.fulfill(status=503,json={'detail':'Respuesta perdida después de guardar'});return
                if existing is None:clarifications.append({'request_id':payload['request_id'],'message':payload['message'],'at':'2026-11-28T12:01:00Z'})
                route.fulfill(json={'saved':True,'duplicate':existing is not None});return
            route.fulfill(status=404,json={'detail':'No fixture for '+method+' '+path})
        page.route('**/api/**',api)
        page.goto(staged_backlot_server+f'/studio?project={pid}#video')
        page.locator('#project-select').select_option(pid)
        expect(page.locator('#project-select')).to_have_value(pid)
        expect(page.locator('#edit-revision')).to_contain_text(str(editor_state['revision']))
        page.locator('#agent-toggle').click()
        expect(page.locator('#agent-request')).to_contain_text('QA context fixture')
        expect(page.locator('#agent-request')).to_contain_text(request['brief'])
        assert page.locator('#agent-request script').count()==0
        field=page.locator('#agent-clarification-text')
        field.fill(request['brief'])
        page.locator('#agent-clarification-form button[type=submit]').click()
        expect(page.locator('#agent-clarification-status')).to_contain_text('Respuesta no confirmada')
        field.fill(request['brief'])
        page.locator('#agent-clarification-form button[type=submit]').click()
        expect(page.locator('.agent-clarification')).to_have_count(1)
        expect(page.locator('#agent-clarifications')).to_contain_text(request['brief'])
        assert len(posts)==2 and posts[0]['request_id']==posts[1]['request_id']
        assert posts[0]['message']==posts[1]['message']==request['brief']
        assert page.locator('#agent-clarifications script').count()==0
        browser.close()


def test_agent_memory_can_be_corrected_and_retired_without_cross_project_access(staged_backlot_server):
    """Synthetic UI/API transport, scoped to the selected project and current revision."""
    import json
    from pathlib import Path
    from urllib.parse import urlparse
    fixture=json.loads(Path('tests/fixtures/editor_existing_project_layout.json').read_text(encoding='utf-8'))
    pid=fixture['project_id'];request={'title':'Memoria QA','brief':'Conservar la negación y la procedencia.'}
    activity={'active':False}
    project={'request':request,'job':{'status':'ready','events':[]},'stages':[],'active':False,'production_pipeline_available':True}
    identity={'schema_version':1,'api_protocol':1,'restart_required':False,'resident':{'sha256':'a'*64},'disk':{'sha256':'a'*64}}
    old={'memory_id':'a'*32,'kind':'explicit_preference','text':'Conservar negaciones.','source_type':'user_statement','source_ref':'conversation:message-10','project_revision':'old','captured_revision_matches':False,'created_at':'2026-11-27T12:00:00Z','instruction_eligible':False,'active':True}
    new={'memory_id':'b'*32,'kind':'explicit_preference','text':'Conservar negaciones y su contexto.','source_type':'user_statement','source_ref':'conversation:message-11','project_revision':'current','captured_revision_matches':True,'created_at':'2026-11-28T12:00:00Z','instruction_eligible':False,'active':True}
    entries=[old];posts=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('OPENMONTAGE_TEST_CHROMIUM'))
        page=browser.new_page()
        page.on('pageerror',lambda error:pytest.fail(f'JavaScript error: {error}'))
        def api(route):
            path=urlparse(route.request.url).path;method=route.request.method
            if path.endswith('/api/health'):route.fulfill(json={'ok':True,'app':'backlot'});return
            if path.endswith('/api/studio/identity'):route.fulfill(json=identity);return
            if path.endswith('/api/studio/bootstrap'):route.fulfill(json={'projects':[{'project_id':pid,'title':request['title']}],'settings':{}});return
            if path.endswith('/api/studio/storage'):route.fulfill(json={'active_projects_dir':'/fixture','configured_projects_dir':'/fixture','available':True});return
            if path.endswith('/api/studio/editor/capabilities'):route.fulfill(json={'commands':[]});return
            if path.endswith('/api/studio/editor/projects'):route.fulfill(json=[{'project_id':pid,'title':request['title']}]);return
            if path==f'/api/studio/editor/{pid}':route.fulfill(json=fixture['state']);return
            if path==f'/api/studio/comfy-history/projects/{pid}':route.fulfill(json={'reports':[]});return
            if path==f'/api/studio/projects/{pid}' and method=='GET':
                project['active']=activity['active'];route.fulfill(json=project);return
            if path==f'/api/studio/clarifications/{pid}' and method=='GET':route.fulfill(json={'clarifications':[],'active':activity['active']});return
            if path==f'/api/studio/projects/{pid}/memory' and method=='GET':
                route.fulfill(json={'project_id':pid,'scope':'project','entries':list(entries),'truncated':False,'agent_active':activity['active']});return
            if path==f'/api/studio/projects/{pid}/memory' and method=='POST':
                payload=route.request.post_data_json;posts.append(payload)
                if activity['active']:
                    route.fulfill(status=409,json={'detail':'Agent active'});return
                if payload['operation']=='remember':
                    entries[0]={**old,'active':False};entries.append({**new,'kind':payload['kind'],'text':payload['text'],'source_ref':payload['source_ref']})
                    route.fulfill(json={'stored':True,'duplicate':False,'memory_id':new['memory_id']});return
                if payload['operation']=='forget':
                    for item in entries:
                        if item['memory_id']==payload['memory_id']:item['active']=False
                    route.fulfill(json={'forgotten':True,'memory_id':payload['memory_id']});return
            route.fulfill(status=404,json={'detail':'No fixture for '+method+' '+path})
        page.route('**/api/**',api)
        page.goto(staged_backlot_server+f'/studio?project={pid}#video')
        page.locator('#project-select').select_option(pid)
        page.locator('#agent-toggle').click()
        expect(page.locator('#agent-memory-list .agent-memory-item')).to_have_count(1)
        expect(page.locator('#agent-memory-add')).to_be_enabled()
        expect(page.locator('#agent-memory-list')).to_contain_text('Guardada con otra revisión del proyecto')
        first=page.locator('#agent-memory-list .agent-memory-item').first
        first.get_by_role('button',name='Corregir').click()
        page.locator('#agent-memory-text').fill(new['text'])
        page.locator('#agent-memory-source').fill(new['source_ref'])
        page.locator('#agent-memory-form').get_by_role('button',name='Guardar corrección').click()
        expect(page.locator('#agent-memory-list .agent-memory-item')).to_have_count(2)
        expect(page.locator('#agent-memory-list')).to_contain_text('Retirada del índice')
        expect(page.locator('#agent-memory-list')).to_contain_text('Coincide con la revisión actual')
        page.locator('#agent-memory-list .agent-memory-item').last.get_by_role('button',name='Retirar del índice').click()
        expect(page.locator('#agent-memory-list .agent-memory-item').last).to_contain_text('Retirada del índice')
        assert [post['operation'] for post in posts]==['remember','forget']
        assert posts[0]['supersedes_id']==old['memory_id']
        assert posts[0]['source_ref']==new['source_ref']
        assert page.locator('#agent-memory-list script').count()==0
        activity['active']=True
        expect(page.locator('#agent-memory-add')).to_be_disabled(timeout=10000)
        expect(page.locator('#agent-memory-save')).to_be_disabled()
        expect(page.locator('#agent-memory-status')).to_contain_text('solo lectura')
        assert [post['operation'] for post in posts]==['remember','forget']
        browser.close()


def test_t2v_availability_identity_and_saved_receipt_recovery(staged_backlot_server):
    """Current Studio flow only; all Wan transport is fixture-backed, with no prompt submission."""
    import json
    from copy import deepcopy
    from pathlib import Path

    fixture = json.loads(Path("tests/fixtures/editor_existing_project_layout.json").read_text(encoding="utf-8"))
    pid = fixture["project_id"]
    request_id = "a" * 32
    state = deepcopy(fixture["state"])
    identity = {"restart_required": True, "resident": {"sha256": "1" * 64}, "disk": {"sha256": "2" * 64}}
    availability = {"available": False, "reason": "Falta un modelo Wan del perfil"}
    result = {"request_id": request_id, "label": "QA sintético guardado", "bytes": 123456,
              "completed_at": "2026-11-28T00:00:00Z", "model": "wan22-14b-t2v-4step"}
    calls = {"availability": 0, "results": 0, "video": 0, "submit": []}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("OPENMONTAGE_TEST_CHROMIUM"))
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/api/health", lambda route: route.fulfill(json={"ok": True, "app": "backlot"}))
        page.route("**/api/studio/identity", lambda route: route.fulfill(json=identity))
        page.route("**/api/studio/bootstrap", lambda route: route.fulfill(json={"projects": [{"project_id": pid, "title": "QA T2V fixture"}]}))
        page.route("**/api/studio/storage", lambda route: route.fulfill(json={"available": True, "active_projects_dir": "fixture", "configured_projects_dir": "fixture"}))
        page.route("**/api/studio/editor/capabilities", lambda route: route.fulfill(json={"commands": []}))
        page.route("**/api/studio/editor/projects", lambda route: route.fulfill(json=[{"project_id": pid, "title": "QA T2V fixture"}]))
        page.route("**/api/studio/comfy-history/projects/**", lambda route: route.fulfill(json={"items": []}))
        page.route(f"**/api/studio/editor/{pid}", lambda route: route.fulfill(json=state))
        page.route(f"**/api/studio/editor/{pid}/render", lambda route: route.fulfill(json={"status": "idle"}))
        page.route(f"**/api/studio/editor/{pid}/source/**", lambda route: route.fulfill(status=204))

        def t2v(route):
            url = route.request.url.split("?")[0]
            if url.endswith("/availability"):
                calls["availability"] += 1
                route.fulfill(json=availability)
            elif url.endswith("/results"):
                calls["results"] += 1
                route.fulfill(json=[result])
            elif url.endswith("/video"):
                calls["video"] += 1
                route.fulfill(status=204)
            elif route.request.method == "POST":
                calls["submit"].append(route.request.post_data_json)
                route.fulfill(status=500, json={"detail": "generation must not be submitted by this test"})
            else:
                route.fulfill(status=404, json={"detail": "unexpected fixture route"})

        page.route(f"**/api/studio/editor/{pid}/text-to-video/**", t2v)
        page.goto(f"{staged_backlot_server}/studio?project={pid}#video")

        mode = page.locator("#mode-text-to-video")
        expect(mode).to_be_disabled()
        expect(page.locator("#text-to-video-status")).to_contain_text("activación")
        expect(page.locator("#backend-warning")).to_be_visible()
        assert calls == {"availability": 0, "results": 0, "video": 0, "submit": []}

        identity["restart_required"] = False
        page.reload()
        expect(page.locator("#backend-warning")).to_be_hidden()
        expect(page.locator("#text-to-video-status")).to_contain_text("Falta un modelo Wan")
        expect(mode).to_be_disabled()
        assert calls["availability"] == 1
        assert calls["results"] == 0 and calls["submit"] == []

        availability.update(available=True, profile="wan22-14b-t2v-4step",
                            workflow="wan22-t2v-4step.json", required_models=6)
        page.reload()
        expect(mode).to_be_enabled()
        expect(page.locator("#text-to-video-prompt")).to_be_enabled()
        expect(page.locator("#text-to-video-results")).to_contain_text("QA sintético guardado")
        expect(page.locator("#media-list .text-video-media")).to_have_count(1)
        page.locator("#mode-text-to-video").click()
        expect(page.locator("#text-to-video-form")).to_be_visible()
        expect(page.locator("#text-to-video-submit")).to_be_enabled()

        page.locator("#text-to-video-results button.quiet-button").first.click()
        expect(page.locator("#preview-video")).to_have_attribute(
            "src", f"/api/studio/editor/{pid}/text-to-video/requests/{request_id}/video"
        )
        expect(page.locator("#viewer-empty")).to_be_hidden()
        expect(page.locator("#text-to-video-results button.primary-button")).to_be_enabled()
        video_status = page.evaluate(
            "async url => (await fetch(url)).status",
            f"/api/studio/editor/{pid}/text-to-video/requests/{request_id}/video",
        )
        assert video_status == 204
        assert calls["availability"] == 2 and calls["results"] == 1
        assert calls["video"] >= 1
        assert calls["submit"] == [] and not errors
        browser.close()


def test_video_inspector_exposes_shared_capability_gated_crossfade(staged_backlot_server):
    """Synthetic UI fixture exercises the shared transition command; it does not render media."""
    import json
    from copy import deepcopy
    from pathlib import Path
    import math

    fixture=json.loads(Path("tests/fixtures/editor_existing_project_layout.json").read_text(encoding="utf-8"))
    pid=fixture["project_id"]
    state=deepcopy(fixture["state"])
    identity={"restart_required":False}
    calls=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("OPENMONTAGE_TEST_CHROMIUM"))
        page=browser.new_page()
        page.route("**/api/health",lambda route:route.fulfill(json={"ok":True,"app":"backlot"}))
        page.route("**/api/studio/identity",lambda route:route.fulfill(json=identity))
        page.route("**/api/studio/bootstrap",lambda route:route.fulfill(json={"projects":[{"project_id":pid,"title":"QA transición"}]}))
        page.route("**/api/studio/storage",lambda route:route.fulfill(json={"available":True,"active_projects_dir":"fixture","configured_projects_dir":"fixture"}))
        page.route("**/api/studio/editor/capabilities",lambda route:route.fulfill(json={"commands":["transition"]}))
        page.route("**/api/studio/editor/projects",lambda route:route.fulfill(json=[{"project_id":pid,"title":"QA transición"}]))
        page.route("**/api/studio/comfy-history/projects/**",lambda route:route.fulfill(json={"items":[]}))
        page.route(f"**/api/studio/editor/{pid}",lambda route:route.fulfill(json=state))
        page.route(f"**/api/studio/editor/{pid}/render",lambda route:route.fulfill(json={"status":"idle"}))
        page.route(f"**/api/studio/editor/{pid}/source/**",lambda route:route.fulfill(status=204))
        def apply(route):
            payload=route.request.post_data_json
            calls.append(payload)
            assert payload["operation"]=="transition"
            assert payload["id"]==state["edit_decisions"]["cuts"][1]["id"]
            assert payload["type"]=="crossfade"
            fps=state["edit_decisions"]["output"]["fps"]
            frames=2*math.floor(payload["duration_seconds"]*fps/2+0.5)
            state["edit_decisions"]["cuts"][1]["transition"]={
                "type":"crossfade","duration_seconds":frames/fps,
                "alignment":"center_source_handles","audio_curve":"linear"}
            state["revision"]+=1
            route.fulfill(json=deepcopy(state))
        page.route(f"**/api/studio/editor/{pid}/command",apply)
        page.goto(f"{staged_backlot_server}/studio?project={pid}#video")
        clips=page.locator("#timeline-tracks .track-row:first-child button.timeline-clip")
        expect(clips).to_have_count(2)
        clips.nth(1).click()
        panel=page.locator("#transition-panel")
        expect(panel).to_be_visible()
        form=page.locator("#transition-form")
        form.locator('[name="type"]').select_option("crossfade")
        form.locator('[name="duration_seconds"]').fill("0.25")
        form.locator('[type="submit"]').click()
        expect(page.locator("#transition-panel")).to_be_visible()
        value=state["edit_decisions"]["cuts"][1]["transition"]
        assert value["duration_seconds"]==0.25 and value["alignment"]=="center_source_handles"
        assert len(calls)==1 and calls[0]["duration_seconds"]==0.25
        identity["restart_required"]=True
        page.reload()
        expect(page.locator("#transition-panel")).to_have_count(0)
        browser.close()

def test_current_studio_navigation_uses_redesigned_modules(staged_backlot_server):
    """Browser contract follows the redesigned shell; endpoint contracts cover auxiliary API workflows."""
    modules = ["video", "audio", "subtitles", "library", "projects", "channels", "sports",
               "thumbnails", "avatars", "clips", "settings"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("OPENMONTAGE_TEST_CHROMIUM"))
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(staged_backlot_server + "/studio", wait_until="domcontentloaded")
        for module in modules:
            nav = page.locator(f'#main-nav [data-module="{module}"]')
            pane = page.locator(f'.module-page[data-page="{module}"]')
            expect(nav).to_be_visible()
            nav.click()
            expect(nav).to_have_attribute("aria-current", "page")
            expect(pane).to_be_visible()
            assert page.locator(".module-page.active").count() == 1
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert errors == []
        browser.close()
