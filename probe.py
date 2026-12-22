import json, urllib.request, time, sys
from Crypto.Hash import keccak

def k256(s):
    k = keccak.new(digest_bits=256); k.update(s.encode() if isinstance(s,str) else s); return k.hexdigest()
def topic(sig): return '0x' + k256(sig)
def sel(sig): return k256(sig)[:8]
def enc_addr(a): return a.lower().replace('0x','').rjust(64,'0')
def enc_u256(x): return hex(x)[2:].rjust(64,'0') if isinstance(x,int) else x.lower().replace('0x','').rjust(64,'0')

EPS = ['https://eth.llamarpc.com','https://eth.drpc.org','https://1rpc.io/eth','https://ethereum.blockpi.network/v1/rpc/public','https://rpc.ankr.com/eth','https://cloudflare-eth.com','https://ethereum-rpc.publicnode.com']
seq=[0]
def rpc(ep, method, params, timeout=25):
    seq[0]+=1
    req=urllib.request.Request(ep, data=json.dumps({'jsonrpc':'2.0','id':seq[0],'method':method,'params':params}).encode(), headers={'Content-Type':'application/json','User-Agent':'probe/3.0'})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())

EP=None; LOG_EP=None; LOG_MODE=None
for ep in EPS:
    try:
        if rpc(ep,'eth_chainId',[], timeout=15).get('result')=='0x1':
            if EP is None: EP=ep
    except Exception: pass
out={'ts':time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
if EP is None:
    json.dump(out, open('/tmp/out.json','w')); print('no rpc'); sys.exit(1)
out['endpoint']=EP
def call(method, params, timeout=25, ep=None):
    try:
        r=rpc(ep or EP, method, params, timeout)
        if 'error' in r: return {'error': r['error']}
        return r.get('result')
    except Exception as e:
        return {'error': str(e)}

latest=int(call('eth_blockNumber',[]),16); out['latest']=latest
# test eth_getLogs per endpoint on a tiny recent range for CreatePool topic
_tt=topic('CreatePool(address,address)')
test={'address':'0xde828fdc3f497f16416d1bb645261c7c6a62dab5','fromBlock':hex(latest-2000),'toBlock':hex(latest),'topics':[_tt]}
probe_logs={}
for ep in EPS:
    r=call('eth_getLogs',[test],timeout=15,ep=ep)
    probe_logs[ep]=(len(r) if isinstance(r,list) else str(r)[:120])
    if isinstance(r,list) and LOG_EP is None:
        LOG_EP=ep; LOG_MODE='rpc'
out['logs_ep_probe']=probe_logs; out['log_ep']=LOG_EP

ROUTER='0x55084ee0fef03f14a305cd24286359a35d735151'
FACTORY='0xde828fdc3f497f16416d1bb645261c7c6a62dab5'
POOL='0xca310b1b942a30ff4b40a5e1b69ab4607ec79bc1'
MESSENGER='0x0a09b370950f69adc4c2fbf8677c7b0047599c9f'
TPS={'router':'0x89ded8a7efaec848cc4230e160dbfdb262008d43276b75d0647d2f96938aefb1',
     'factory':'0x49bfd670ac08989bf5679bb1c6712d341863112f5c45bb177a44a914e5f7babe',
     'pool':'0xc0b7e3fe79bbbec38a22ad59ef1c4e3b5ac5562452b55879fa1383d399e11349',
     'messenger':'0xee560fcea50fd6f0fb5a7e8b6fec572164ee8b354d215bcc397702b486b82888'}
db={}
for k,tx in TPS.items():
    r=call('eth_getTransactionByHash',[tx])
    db[k]=int(r['blockNumber'],16) if isinstance(r,dict) and r.get('blockNumber') else None
out['deploy_blocks']=db

def _gl(addr, tp, start, end, depth=0):
    r=call('eth_getLogs',[{'address':addr,'fromBlock':hex(start),'toBlock':hex(end),'topics':tp}], timeout=25, ep=LOG_EP)
    if isinstance(r,list): return r
    if depth>=3: return {'error': str(r)[:100]}
    mid=(start+end)//2
    a=_gl(addr,tp,start,mid,depth+1); b=_gl(addr,tp,mid+1,end,depth+1)
    return a+b if isinstance(a,list) and isinstance(b,list) else {'error':'chunkfail'}
def getlogs(addr, tp, start, end):
    if LOG_EP is None or start is None: return {'error':'no log endpoint'}
    r=call('eth_getLogs',[{'address':addr,'fromBlock':hex(start),'toBlock':hex(end),'topics':tp}], timeout=30, ep=LOG_EP)
    if isinstance(r,list): return r
    logs=[]; n=17; step=(end-start)//n+1; cur=start
    while cur<=end:
        hi=min(cur+step-1,end)
        rr=_gl(addr,tp,cur,hi)
        if not isinstance(rr,list): return rr
        logs+=rr; cur=hi+1
    return logs

print('phase1', flush=True)
create_logs=getlogs(FACTORY, [topic('CreatePool(address,address)')], db['factory'], latest)
pools=[]
for l in create_logs if isinstance(create_logs,list) else []:
    d=l['data'][2:]
    pools.append({'pool':'0x'+d[24:64],'operations':'0x'+d[88:128],'block':int(l['blockNumber'],16)})
out['createpool_count']=len(pools) if isinstance(create_logs,list) else create_logs
out['pools']=pools[:30]

names=['UpdatePoolAuthorizaton(address,bool)','UpdateXChainPoolAuthorization(address,uint16,bytes32,bool)','UpdateXChainCallerAuthorization(address,uint16,bytes32,bool)','UpdateXChainMessengerAuthorization(address,address,bool)','UpdateXChainMessengerCallerAuthorization(address,address,bool)','UpdateLimitOrderGuardian(address)']
evout={}
for n in names:
    logs=getlogs(ROUTER, [topic(n)], db['router'], latest)
    items=[]
    if isinstance(logs,list):
        for l in logs[:200]:
            items.append({'tx':l['transactionHash'],'block':int(l['blockNumber'],16),'topics':l['topics'],'data':l['data']})
        evout[n]={'count':len(logs),'items':items}
    else:
        evout[n]=logs
out['router_events']=evout
print('phase2 done', {k:(v.get('count') if isinstance(v,dict) else v) for k,v in evout.items()}, flush=True)

msgev={}
for n in ['WormholeSend(bytes32,uint256,uint256)','WormholeSendFast(bytes32,uint256,uint256)','WormholeReceive(bytes32)']:
    logs=getlogs(MESSENGER, [topic(n)], db['messenger'], latest)
    if isinstance(logs,list):
        msgev[n]={'count':len(logs),'last':[{'block':int(l['blockNumber'],16),'tx':l['transactionHash'],'data':l['data']} for l in logs[-3:]]}
    else: msgev[n]=logs
out['messenger_events']=msgev
print('phase3 done', flush=True)

# 1) CreatePool
create_logs=getlogs(FACTORY, [topic('CreatePool(address,address)')], db['factory'], latest)
pools=[]
for l in create_logs if isinstance(create_logs,list) else []:
    d=l['data'][2:]
    pools.append({'pool':'0x'+d[24:64],'operations':'0x'+d[88:128],'block':int(l['blockNumber'],16)})
out['createpool_count']=len(pools) if isinstance(create_logs,list) else create_logs
out['pools']=pools[:30]

# 2) Router auth events
names=['UpdatePoolAuthorizaton(address,bool)','UpdateXChainPoolAuthorization(address,uint16,bytes32,bool)','UpdateXChainCallerAuthorization(address,uint16,bytes32,bool)','UpdateXChainMessengerAuthorization(address,address,bool)','UpdateXChainMessengerCallerAuthorization(address,address,bool)','UpdateLimitOrderGuardian(address)']
evout={}
for n in names:
    logs=getlogs(ROUTER, [topic(n)], db['router'], latest)
    items=[]
    if isinstance(logs,list):
        for l in logs[:200]:
            items.append({'tx':l['transactionHash'],'block':int(l['blockNumber'],16),'topics':l['topics'],'data':l['data']})
        evout[n]={'count':len(logs),'items':items}
    else:
        evout[n]=logs
out['router_events']=evout
print('phase2 done', {k:(v.get('count') if isinstance(v,dict) else v) for k,v in evout.items()}, flush=True)

# 3) Messenger events (counts only + last 3)
msgev={}
for n in ['WormholeSend(bytes32,uint256,uint256)','WormholeSendFast(bytes32,uint256,uint256)','WormholeReceive(bytes32)']:
    logs=getlogs(MESSENGER, [topic(n)], db['messenger'], latest)
    if isinstance(logs,list):
        msgev[n]={'count':len(logs),'last':[{'block':int(l['blockNumber'],16),'tx':l['transactionHash'],'data':l['data']} for l in logs[-3:]]}
    else: msgev[n]=logs
out['messenger_events']=msgev

# 4) pool reads for created pools
TOKENS={'USDC':'0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48','WETH':'0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2','USDT':'0xdac17f958d2ee523a2206206994597c13d831ec7','DAI':'0x6b175474e89094c44da98b954eedeac495271d0f','WBTC':'0x2260fac5e5542a773aa44fbcfedf7c193bc2c599'}
def ethcall(to, data): return call('eth_call',[{'to':to,'data':data},'latest'])
poolinfo={}
for p in pools[:20]:
    a=p['pool']; info={}
    info['operations']=ethcall(a,'0x'+sel('operations()'))
    info['router']=ethcall(a,'0x'+sel('router()'))
    info['signerConfiguration']=ethcall(a,'0x'+sel('signerConfiguration()'))
    info['authorizedPools']=ethcall(ROUTER,'0x'+sel('authorizedPools(address)')+enc_addr(a))
    bals={}
    for tn,ta in TOKENS.items():
        r=ethcall(ta,'0x'+sel('balanceOf(address)')+enc_addr(a))
        try: bals[tn]=int(r,16)
        except Exception: bals[tn]=r
    info['balances']=bals
    poolinfo[a]=info
out['pool_info']=poolinfo
print('phase4 done', len(poolinfo), flush=True)

# 5) possible AavePortal + callee auth
PORTAL='0xfae849108f2a63abe3bab17e21be077d07e7a9a2'
pi={}
c=call('eth_getCode',[PORTAL,'latest']); pi['code_len']= len(c)//2-1 if isinstance(c,str) and c.startswith('0x') else c
for fn in ['owner()','killswitch()','frozen()','hashflowRouter()','wormholeMessenger()','aavePool()']:
    pi[fn]=ethcall(PORTAL,'0x'+sel(fn))
for cid in [1,2,3,4,5,6,10,20,137]:
    pi['remotePortals(%d)'%cid]=ethcall(PORTAL,'0x'+sel('remotePortals(uint16)')+enc_u256(cid))
pi['callee_messenger_auth']=ethcall(ROUTER,'0x'+sel('authorizedXChainMessengersByCallee(address,address)')+enc_addr(PORTAL)+enc_addr(MESSENGER))
out['portal']=pi

# 6) messenger extra reads
me={}
for cid in [1,20,30,137,10,42161]:
    me['xChainRemotes(%d)'%cid]=call('eth_call',[{'to':MESSENGER,'data':'0x'+sel('xChainRemotes(uint16)')+enc_u256(cid)},'latest'])
    me['hChainToWormhole(%d)'%cid]=ethcall(MESSENGER,'0x'+sel('hChainIdToWormholeChainId(uint16)')+enc_u256(cid))
out['messenger_extra']=me
out['router_reads']={}
for fn,data in [('limitOrderGuardian()','0x'+sel('limitOrderGuardian()')),('owner()','0x'+sel('owner()')),('factory()','0x'+sel('factory()'))]:
    out['router_reads'][fn]=ethcall(ROUTER,data)
out['factory_reads']={'owner()':ethcall(FACTORY,'0x'+sel('owner()')),'_poolImpl()':ethcall(FACTORY,'0x'+sel('_poolImpl()'))}

json.dump(out, open('/tmp/out.json','w'), indent=0)
print('ok', len(json.dumps(out)))
