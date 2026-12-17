"""Regression tests for strict, two-pass photo observation and preview boundaries."""
import ast
import io
import json
from pathlib import Path
import unittest
import numpy as np
from PIL import Image
SOURCE=Path(__file__).with_name('studio.py')
TREE=ast.parse(SOURCE.read_text(encoding='utf-8'))
NAMES={'PHOTO_ANALYSIS_FIELDS','PHOTO_ENUMS','PHOTO_COLORS','PHOTO_TONES','photo_tone_matches','verify_photo_colors','photo_analysis_prompt','parse_photo_analysis','photo_preview_parameters','observe_photo'}
nodes=[n for n in TREE.body if (isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id in NAMES) or (isinstance(n,ast.FunctionDef) and n.name in NAMES)]
NS={'json':json,'np':np}
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(SOURCE),'exec'),NS)

def parse(part,values,clear=None):
    return NS['parse_photo_analysis'](json.dumps({'appearance':values,'clear':list(values) if clear is None else clear}),part)

class PhotoAnalysisTests(unittest.TestCase):
    def test_invalid_numeric_ratios_and_unconfirmed_colors_rejected(self):
        result=parse('head',{'hair_style':'updo','hair_length':0.8,'hair_amount':1.2,'eye_shape_size':.95,'skin_color':'#e3c4aa','hair_color':'#600080'},['hair_style','hair_length','hair_amount','eye_shape_size','skin_color'])
        self.assertEqual(result,{'hair_style':'updo','skin_color':'#e3c4aa','_review':{'hair_color':'#600080'}})
        self.assertEqual(NS['photo_preview_parameters'](result),{'skin_color':'#e3c4aa','hair_style':'updo'})

    def test_upper_body_cannot_claim_bottom_or_full_body(self):
        result=parse('clothing',{'scope':'upper_body','body_proportion':'slender','garment_type':'robe','garment_pattern':'floral','top_color':'#9B6454','top_style':'long_sleeve','bottom_style':'skirt','bottom_color':'#FFFFFF'})
        self.assertEqual(result,{'scope':'upper_body','garment_type':'robe','garment_pattern':'floral','top_color':'#9b6454','top_style':'long_sleeve'})
        self.assertEqual(NS['photo_preview_parameters'](result),{'top_color':'#9b6454','top_style':'long_sleeve'})

    def test_full_body_keeps_supported_visible_values(self):
        result=parse('clothing',{'scope':'full_body','body_proportion':'athletic','top_style':'short_sleeve','garment_type':'shirt','bottom_style':'pants','bottom_color':'#223344'})
        self.assertEqual(NS['photo_preview_parameters'](result),{'top_style':'short_sleeve','bottom_style':'pants','bottom_color':'#223344'})

    def test_missing_scope_never_invents_clothes(self):
        self.assertEqual(parse('clothing',{'top_color':'#270000','bottom_style':'pants','body_proportion':'slender'}),{'_review':{'top_color':'#270000'}})

    def test_invalid_payload_and_fenced_json(self):
        with self.assertRaises(ValueError): NS['parse_photo_analysis']('{"appearance":[]}','head')
        result=NS['parse_photo_analysis']('~~~json\n{"appearance":{"hair_color":"#000000",},"clear":["hair_color"]}\n~~~','head')
        self.assertEqual(result,{'hair_color':'#000000'})

    def test_two_pass_requests_and_partial_result(self):
        calls=[]
        class Opener:
            def open(self,request,timeout):
                calls.append((request.full_url,json.loads(request.data)))
                if len(calls)==2: raise ValueError("wardrobe unavailable")
                answer=json.dumps({"hair_structure":"visible_bun"} if len(calls)==3 else {"hair_style":"updo","face_shape":"oval","eye_shape_size":"almond"})
                return io.BytesIO(json.dumps({"choices":[{"message":{"content":answer}}]}).encode())
        report,warnings=NS["observe_photo"]("http://127.0.0.1:1234/v1","test","data:image/jpeg;base64,fixture",opener=Opener())
        self.assertEqual(report,{"hair_style":"updo","face_shape":"oval","eye_shape_size":"almond"})
        self.assertEqual(len(warnings),1); self.assertEqual(len(calls),3)
        self.assertTrue(all(url=="http://127.0.0.1:1234/v1/chat/completions" for url,_ in calls))
        self.assertIn("髮髻",calls[0][1]["messages"][0]["content"][0]["text"])
        self.assertIn("古裝長袍",calls[1][1]["messages"][0]["content"][0]["text"])
        self.assertTrue(all(item["messages"][0]["content"][1]["image_url"]["url"]=="data:image/jpeg;base64,fixture" for _,item in calls))
        with self.assertRaises(ValueError):
            NS["observe_photo"]("https://external.example/v1","test","private",opener=Opener())
        self.assertEqual(len(calls),3)

    def test_flat_report_no_extra_clear_list_needed(self):
        report=NS["parse_photo_analysis"]('{"hair_style":"updo","hair_color":"#25120B","hair_length":null}',"head")
        self.assertEqual(report,{"hair_style":"updo","hair_color":"#25120b"})
        self.assertEqual(NS["photo_preview_parameters"](report),report)

    def test_sparse_result_retry_and_scope(self):
        replies=[
            {"hair_style":"updo"},
            {"hair_style":"updo","hair_color":"#221a12","skin_color":"#cfa984"},
            {"garment_type":"robe"},
            {"scope":"upper_body","garment_type":"robe","top_color":"#9b6454","top_style":"long_sleeve","garment_pattern":"floral","bottom_style":"pants"},
            {"hair_structure":"visible_bun"}
        ]
        class Opener:
            def open(self,request,timeout):
                answer=json.dumps(replies.pop(0))
                return io.BytesIO(json.dumps({"choices":[{"message":{"content":answer}}]}).encode())
        report,warnings=NS["observe_photo"]("http://localhost/v1","test","fixture",opener=Opener())
        self.assertEqual(replies,[])
        self.assertEqual(warnings,[])
        self.assertEqual(report["garment_type"],"robe")
        self.assertEqual(report["hair_color"],"#221a12")
        self.assertNotIn("bottom_style",report)

    def test_two_distinct_photos_hair_structure_overrides_biased_first_pass(self):
        calls=[]
        class Opener:
            def open(self,request,timeout):
                payload=json.loads(request.data); message=payload['messages'][0]['content']
                url=message[1]['image_url']['url']; prompt=message[0]['text']; calls.append(url)
                if 'hair_structure' in prompt:
                    value={'hair_structure':'visible_bun'} if url.endswith('one') else {'hair_structure':'loose_past_shoulders','hair_fringe':'straight','hair_color':'#33251f'}
                elif 'garment_type' in prompt:
                    value={'scope':'upper_body','garment_type':'robe','top_color':'#b67474','top_style':'long_sleeve'} if url.endswith('one') else {'scope':'upper_body','garment_type':'blouse','top_style':'sleeveless','top_color':'#e5d3bd'}
                else: value={'hair_style':'updo','hair_length':'medium','face_shape':'oval','eye_shape_size':'almond'}
                return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(value)}}]}).encode())
        report1,_=NS['observe_photo']('http://localhost/v1','test','data:one',opener=Opener())
        report2,warnings=NS['observe_photo']('http://localhost/v1','test','data:two',opener=Opener())
        self.assertEqual(calls,['data:one']*3+['data:two']*3)
        self.assertEqual(NS['photo_preview_parameters'](report1)['hair_style'],'updo')
        settings=NS['photo_preview_parameters'](report2)
        self.assertEqual(settings['hair_style'],'long')
        self.assertEqual(settings['hair_fringe'],'straight')
        self.assertEqual(settings['top_style'],'sleeveless')
        self.assertNotIn('garment_type',settings); self.assertNotIn('bottom_style',settings)
        self.assertTrue(warnings)
    def test_unverified_updo_not_auto_applied(self):
        items=[{'hair_style':'updo','face_shape':'oval','eye_shape_size':'almond'},{'scope':'upper_body','garment_type':'blouse','top_style':'sleeveless'},{}]
        class Opener:
            def open(self,request,timeout):
                return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(items.pop(0))}}]}).encode())
        report,_=NS['observe_photo']('http://localhost/v1','test','data:fixture',opener=Opener())
        self.assertNotIn('hair_style',NS['photo_preview_parameters'](report))
        self.assertEqual(report['_review']['hair_style'],'updo')
    def test_requests_focus_separate_fields(self):
        prompt=NS['photo_analysis_prompt']
        self.assertIn('updo',prompt('head')); self.assertNotIn('bottom_style',prompt('head'))
        self.assertIn('robe',prompt('clothing')); self.assertNotIn('hair_style',prompt('clothing'))

    def test_unquoted_whitelisted_scalars_and_unsafe_unknowns(self):
        parse=NS['parse_photo_analysis']
        self.assertEqual(parse('觀察：{"hair_style":medium, "hair_color":#31261D, "skin_color":null}','head'),{'hair_style':'medium','hair_color':'#31261d'})
        with self.assertRaises(ValueError): parse('{"hair_style":exec("bad")}', 'head')

    def test_invalid_json_retries_then_keeps_good_head(self):
        replies=['{"hair_style":???}', '{"hair_style":"medium","face_shape":"oval","eye_shape_size":"almond"}', '{"scope":"upper_body","top_style":"sleeveless","garment_type":"blouse"}', '{"hair_structure":"loose_to_shoulders","hair_fringe":"straight"}']
        class Opener:
            def open(self,request,timeout):
                return io.BytesIO(json.dumps({'choices':[{'message':{'content':replies.pop(0)}}]}).encode())
        a,warning=NS['observe_photo']('http://localhost/v1','test','fixture',opener=Opener());self.assertEqual(replies,[])
        self.assertEqual(a['hair_style'],'medium');self.assertEqual(a['hair_length'],'medium');self.assertEqual(a['face_shape'],'oval');self.assertFalse(warning)

    def test_four_color_failure_cases_and_wardrobe_scope(self):
        # Synthetic swatches, not the user's reference photos. Test both
        # semantic disagreement and absence of matching actual pixels.
        cases=[
            ('visible_bun','#0090ff','dark','#be8a71','orange','#33241f','#a85832',False),
            ('visible_tail','#28211e','dark','#e5e5e5','gray','#28211e','#bdbdbd',True),
            ('loose_past_shoulders','#ffffff','brown','#e4dcc9','beige','#897052','#ddd4bc',False),
            ('loose_to_shoulders','#ff00ff','pink','#e889b2','dark','#d69bad','#171717',False),
        ]
        for hair,guess,tone,top_guess,top_tone,actual_hair,actual_top,valid in cases:
            with self.subTest(hair=hair):
                im=Image.new('RGB',(140,100),actual_hair); im.paste(actual_top,(0,50,140,100))
                response=[{'hair_style':'short','hair_color':guess,'face_shape':'oval','eye_shape_size':'almond'}, {'scope':'upper_body','garment_type':'robe','top_style':'sleeveless','top_color':top_guess}, {'hair_structure':hair,'hair_color':guess,'hair_length':'long'}, {'hair_tone':tone,'top_tone':top_tone}]
                class Opener:
                    def open(self,request,timeout):return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(response.pop(0))}}]}).encode())
                report,warnings=NS['observe_photo']('http://localhost/v1','test','fixture',opener=Opener(),image=im)
                self.assertFalse(response)
                preview=NS['photo_preview_parameters'](report)
                self.assertNotIn('garment_type',preview); self.assertNotIn('bottom_style',preview)
                if valid:self.assertIn('hair_color',preview);self.assertEqual(preview['hair_length'],'long')
                else:self.assertNotIn('hair_color',preview);self.assertIn('hair_color',report['_review'])
                if hair=='loose_to_shoulders':self.assertNotIn('top_color',preview);self.assertEqual(preview['hair_style'],'medium')
                if hair=='loose_past_shoulders':self.assertEqual(preview['hair_style'],'long')

    def test_oblique_projection_rejected_without_removing_geometry(self):
        path=SOURCE.with_name('texture.py')
        # No OpenCV is needed for the pure symmetry gate.
        node=next(n for n in ast.parse(path.read_text(encoding='utf-8')).body if isinstance(n,ast.FunctionDef) and n.name=='frontal_projection_ok')
        ns={'np':np}; exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),'exec'),ns)
        p=np.array([[10,20],[50,20],[30,36],[16,51],[44,51]],float)
        self.assertTrue(ns['frontal_projection_ok'](p))
        r=np.array([[.8,-.6],[.6,.8]]); self.assertTrue(ns['frontal_projection_ok'](p@r.T))
        p[2,0]+=14; self.assertFalse(ns['frontal_projection_ok'](p))
        self.assertFalse(ns['frontal_projection_ok'](np.zeros((5,2))))

if __name__=='__main__':unittest.main()
