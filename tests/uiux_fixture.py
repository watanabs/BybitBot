"""Isolated UI fixture server. No Bybit clients, engines, or production writes.
Run: python tests/uiux_fixture.py --port 8877
All controls mutate fake processes and a temporary directory only.
"""
import argparse
import copy
from http.server import ThreadingHTTPServer
import json
import math
from pathlib import Path
import sys
import tempfile
import threading
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bybit_bot import BotError, D, ROOT, load_config
from dashboard import Controller, make_handler

class FakeProcess:
    def __init__(self): self.code=None
    def poll(self): return self.code
    def send_signal(self,_): self.code=0

class FixtureController(Controller):
    def __init__(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='basis-uiux-')
        self.runtime=Path(self.tmp.name)
        self.lock=threading.Lock()
        self.config={k:str(v) if isinstance(v,D) else v for k,v in load_config(ROOT/'config.json').items()}
        self.process=None; self.mode=None; self.research_process=None
        self.research_kind=None; self.scenario='paper'; self.calls=[]
        self.reset('paper')

    def reset(self,scenario):
        self.scenario=scenario; self.calls=[]
        for flag in ('STOP','FLATTEN'): (self.runtime/flag).unlink(missing_ok=True)
        self.mode='live' if scenario=='live' else 'paper'
        self.process=None if scenario in ('stopped','holdings','dust','demo') else FakeProcess()
        if scenario=='paused': (self.runtime/'STOP').touch()

    def edit_eligibility(self):
        reasons=[]
        if self.running(): reasons.append(f'{self.mode.title()} engine is running')
        if self.scenario in ('holdings','dust','pending'): reasons.append(f'paper-BTCUSDT: {self.scenario}')
        return {'allowed':not reasons,'reasons':reasons,'note':'Save also checks the installation lock.'}

    def status(self,mode):
        now=time.time(); held=self.scenario in ('holdings','dust','pending','live') and mode==self.mode
        base={'cash':'80' if held else self.config['budget_usdt'],'qty':'0.00025' if held and self.scenario!='dust' else '0','dust_qty':'0.000001' if self.scenario=='dust' and held else '0','realized_pnl':'1.25','peak_equity':self.config['budget_usdt'],'daily_halted':self.scenario=='halted','drawdown_halted':False,'day_entries':2,'latest':{'bid':'64000','ask':'64001'},'heartbeat':int(now)-1,'pending':{'order_id':'fixture-pending','side':'Buy'} if self.scenario=='pending' else None,'market_data':{'transport':'websocket','fresh':True,'entries_ready':True,'quote_age_seconds':1,'observed_at':now}}
        events=[{'id':5,'timestamp':int(now*1000)-1000,'kind':'signal','signal':'Hold','reason':'No new completed-candle EMA crossover','symbol':self.config['symbol']},{'id':4,'timestamp':int(now*1000)-60000,'kind':'fill','side':'Buy','qty':'0.00025','value':'16','reason':'Confirmed synthetic fixture fill'},{'id':3,'timestamp':int(now*1000)-61000,'kind':'intent','side':'Buy','qty':'0.00025','value':'16','reason':'Synthetic request; awaiting confirmation'},{'id':2,'timestamp':int(now*1000)-120000,'kind':'error','message':'Fixture connection recovered; no real exchange used'},{'id':1,'timestamp':int(now*1000)-180000,'kind':'signal','signal':'Buy','reason':'Bullish EMA crossover in fixture history'}]
        return {'mode':mode,'running':self.running(),'active_mode':self.mode,'entries_paused':(self.runtime/'STOP').exists(),'flatten_requested':(self.runtime/'FLATTEN').exists(),'exit_code':self.process.poll() if self.process else None,'config':self.config,'state':base,'events':events,'reports':{},'research_running':False,'research_exit_code':None,'research_kind':None,'research_log':'Fixture only — no research process.','engine_log':'Isolated UI fixture. No orders are sent.','edit_eligibility':self.edit_eligibility(),'server_time':now,'control_context_required':True}

    def chart(self,mode,seconds):
        end=int(time.time()*1000);count=1 if seconds<60 else 80
        points=[{'time':end-(count-1-i)*seconds*1000,'close':64000+math.sin(i/6)*180+i*3} for i in range(count)]
        return {'mode':mode,'symbol':self.config['symbol'],'interval_seconds':seconds,'points':points,'quote':points[-1]['close'],'observed_at':end,'preview':mode=='demo','kind':'demo-samples' if mode=='demo' and seconds<60 else 'demo-candles' if mode=='demo' else 'samples' if seconds<60 else 'candles'}

    def start(self,mode,acknowledgement):
        if self.running(): raise BotError('Engine already running')
        if mode=='live' and acknowledgement!='LIVE': raise BotError('Type LIVE')
        self.calls.append(('start',mode)); self.mode=mode; self.process=FakeProcess()

    def control(self,action,mode,acknowledgement=''):
        # The production context and flag logic executes only on temporary files.
        super().control(action,mode,acknowledgement)
        self.calls.append((action,mode))

    def update_config(self,changes,pair_mode=None):
        if not self.edit_eligibility()['allowed']: raise BotError('Existing holdings, dust, or engine prevent settings changes')
        if changes.get('max_order_usdt') and float(changes['max_order_usdt'])>float(changes.get('budget_usdt',self.config['budget_usdt'])): raise BotError('max_order_usdt must not exceed budget_usdt')
        self.calls.append(('config',changes)); self.config.update(changes)
        if pair_mode: self.config['model_filter']=False

    def markets(self,mode,force=False):
        return {'pairs':[{'symbol':s} for s in ('BTCUSDT','ETHUSDT','SOLUSDT')],'verified':False,'error':'Offline fixture; no venue request','candidates':[]}

    def research(self,kind,source):
        self.calls.append(('research',kind))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8877);args=parser.parse_args()
    controller=FixtureController()
    handler=make_handler(controller,'fixture-token',args.port)
    class FixtureHandler(handler):
        def do_POST(self):
            if self.path=='/__fixture':
                if not self.request_origin(): return self.send(403,{'error':'Local fixture only'})
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                controller.reset(body['scenario']);return self.send(200,{'ok':True})
            return super().do_POST()
        def do_GET(self):
            if self.path=='/__calls':
                if not self.request_origin(): return self.send(403,{'error':'Local fixture only'})
                return self.send(200,controller.calls)
            return super().do_GET()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),FixtureHandler)
    print(f'Isolated fixture: http://127.0.0.1:{args.port}',flush=True)
    try: server.serve_forever()
    finally: server.server_close();controller.tmp.cleanup()
if __name__=='__main__':main()
