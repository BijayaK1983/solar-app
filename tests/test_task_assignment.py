# Tests for the Task Assignment additions: calendar, form warnings and job sheets.
# Runs against fake-supabase.js (no real data touched).
import asyncio, json, pathlib, datetime
from playwright.async_api import async_playwright

HERE = pathlib.Path(__file__).resolve().parent
html = (HERE.parent / 'solar_business_app.html').read_text(encoding='utf-8')
html = html.replace('<script src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2"></script>', '<script src="fake-supabase.js"></script>')
TEST = HERE / 'app_under_test.html'; TEST.write_text(html, encoding='utf-8')

today = datetime.date.today()
ago = lambda n: (today - datetime.timedelta(days=n)).isoformat()
ahead = lambda n: (today + datetime.timedelta(days=n)).isoformat()

SEED = f"""
__db.customers = [
  {{id:1,name:'Asha Lead',city:'Puri',category:'1KW',price:65000,priority:'Medium',stage_index:0,stage_dates:{{lead:'{ago(10)}'}},app_no:'PMGSY-2026-0001',work_order_no:''}},
  {{id:2,name:'Bina Approved',city:'Cuttack',phone:'98765 43210',category:'1KW',price:65000,priority:'High',stage_index:5,stage_dates:{{lead:'{ago(30)}',approved:'{ago(1)}'}},app_no:'PMGSY-2026-0002',work_order_no:''}},
  {{id:3,name:'Chitra Paid',city:'Bhubaneswar',category:'1KW',price:65000,priority:'Low',stage_index:7,stage_dates:{{lead:'{ago(40)}',approved:'{ago(20)}',paid:'{ago(2)}'}},app_no:'PMGSY-2026-0003',work_order_no:'WO-2026-0001'}},
  {{id:4,name:'Dev Connected',city:'Puri',category:'3KW',price:185000,priority:'Medium',stage_index:10,stage_dates:{{lead:'{ago(60)}',installed:'{ago(20)}',connected:'{ago(0)}'}},app_no:'PMGSY-2026-0004',work_order_no:'WO-2026-0002'}}
];
__db.teams = [{{id:1,name:'Team 1',zone:'Puri',electrician:'Karthik',electrician_phone:'+91 90000 00001',helper:'Basu',helper_phone:''}},{{id:2,name:'Team 2',zone:'Cuttack'}}];
__db.inventory = [{{id:10,name:'450W Panel',category:'Panel',stock:4,reorder:1,cost:15000}},{{id:11,name:'1KW Inverter',category:'Inverter',stock:5,reorder:1,cost:20000}}];
__db.app_settings[0].category_bom = {{'1KW':[{{itemId:10,qty:3}},{{itemId:11,qty:1}}],'3KW':[],'5KW':[]}};
__db.assignments = [
  {{id:50,customer_id:3,team_id:1,date:'{ahead(2)}',status:'Scheduled',notes:'Roof access via back stairs'}},
  {{id:51,customer_id:4,team_id:1,date:'{ahead(2)}',status:'Completed',stock_deducted:true}}
];
"""

results = []
def check(name, ok, detail=''):
    results.append(ok); print(('PASS ' if ok else 'FAIL ') + name + (f'  [{detail}]' if detail and not ok else ''))

async def main():
  async with async_playwright() as p:
    b = await p.chromium.launch(); ctx = await b.new_context(); pg = await ctx.new_page()
    errs, dialogs = [], []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    state = {'answer': True}
    async def ond(d):
      dialogs.append(d.message)
      if d.type == 'prompt': await d.accept('Test Device')
      elif state['answer']: await d.accept()
      else: await d.dismiss()
    pg.on('dialog', lambda d: asyncio.ensure_future(ond(d)))
    await pg.goto(TEST.as_uri()); await pg.wait_for_timeout(500)
    await pg.evaluate(SEED + "loadAllData().then(renderEverything)"); await pg.wait_for_timeout(300)

    # assignment checks: same team same date
    await pg.evaluate("document.querySelector('.tab-btn[data-tab=assign]').click(); openAssignForm(2)")
    init = await pg.evaluate("document.getElementById('assignChecks').innerText")
    check('form shows material shortage on open', 'Material short' in init and '2 × 450W Panel' in init, init)
    check('form warns payment not recorded', 'Payment is not recorded' in init, init)
    await pg.select_option('#assignTeam', '1'); await pg.fill('#assignDate', ahead(2)); await pg.dispatch_event('#assignDate', 'change')
    chk = await pg.evaluate("document.getElementById('assignChecks').innerText")
    check('double-booking warning shown', 'already has 1 installation' in chk, chk)
    check('material shortage shown on form', 'Material short' in chk, chk)
    await pg.evaluate("openAssignForm(3)")
    ok = await pg.evaluate("document.getElementById('assignChecks').innerText")
    check('scheduled-first job has its material', 'All material' in ok and 'Payment' not in ok, ok)
    await pg.evaluate("document.querySelector('.tab-btn[data-tab=assign]').click()")

    # 10 calendar
    await pg.evaluate("setAssignView('calendar')")
    chips = await pg.evaluate("[...document.querySelectorAll('#calGrid .cal-chip')].map(c=>[c.textContent,c.classList.contains('clash')])")
    check('list hidden in calendar view', await pg.evaluate("document.getElementById('assignListWrap').style.display") == 'none')
    check('calendar shows scheduled jobs', any('Chitra Paid' in c[0] for c in chips), chips)
    check('completed/other jobs not marked clash wrongly', all(not c[1] for c in chips), chips)

    # 11 save new assignment -> offers job sheet
    dialogs.clear()
    await pg.evaluate("openAssignForm(2)"); await pg.select_option('#assignTeam', '1'); await pg.fill('#assignDate', ahead(2))
    await pg.evaluate("saveAssignment()"); await pg.wait_for_timeout(400)
    check('new assignment offers to send job sheet', any('Send the job sheet' in d for d in dialogs), dialogs)
    check('job sheet modal open', await pg.evaluate("document.getElementById('sendOverlay').classList.contains('open')"))
    text = await pg.input_value('#sendText')
    check('job sheet has customer, phone and material', 'Bina Approved' in text and '98765 43210' in text and '3 × 450W Panel' in text, text)
    btns = await pg.evaluate("[...document.querySelectorAll('#sendButtons button')].map(b=>b.getAttribute('onclick'))")
    check('WhatsApp button uses electrician number with 91', any("'919000000001'" in (x or '') for x in btns), btns)
    clash = await pg.evaluate("[...document.querySelectorAll('#calGrid .cal-chip.clash')].length")
    check('calendar now flags the double booking', clash == 2, clash)
    await pg.evaluate("closeModal('sendOverlay')")
    await pg.evaluate("setAssignView('list')")
    sendBtns = await pg.evaluate("[...document.querySelectorAll('#assignBody button')].filter(b=>b.textContent.includes('Send')).length")
    check('list has a Send button per assignment', sendBtns == 3, sendBtns)

    check('no page errors', not errs, errs)
    await b.close()
  TEST.unlink()
  print(f"\n{sum(results)}/{len(results)} passed")

asyncio.run(main())
