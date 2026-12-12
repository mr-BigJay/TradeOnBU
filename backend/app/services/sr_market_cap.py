"""CoinGecko circulating market caps for verified crypto identities, S/R only."""
import json
import logging
import os
import time
from math import isfinite
from pathlib import Path

LOG=logging.getLogger(__name__)
URL="https://api.coingecko.com/api/v3/coins/markets"
TTL=6*3600
MAX_AGE=72*3600
# Explicit identities avoid ticker collisions and tokenized stocks.
# Extend this catalogue when new legitimate Bitunix contracts are verified.
COINS=dict(part.split(":") for part in """
BTC:bitcoin ETH:ethereum BNB:binancecoin XRP:ripple SOL:solana TRX:tron
DOGE:dogecoin ADA:cardano HYPE:hyperliquid BCH:bitcoin-cash LINK:chainlink
XMR:monero XLM:stellar ZEC:zcash LTC:litecoin SUI:sui AVAX:avalanche-2
HBAR:hedera-hashgraph TON:the-open-network DOT:polkadot UNI:uniswap
SHIB:shiba-inu PEPE:pepe BONK:bonk FLOKI:floki NEAR:near ICP:internet-computer
ETC:ethereum-classic APT:aptos TAO:bittensor KAS:kaspa RENDER:render-token
FIL:filecoin ATOM:cosmos ALGO:algorand VET:vechain QNT:quant-network
DASH:dash DCR:decred XTZ:tezos AAVE:aave ONDO:ondo-finance ENA:ethena
CRV:curve-dao-token MKR:maker SKY:sky MNT:mantle OKB:okb CRO:crypto-com-chain
BGB:bitget-token KCS:kucoin-shares GT:gatechain-token LEO:leo-token
JUP:jupiter-exchange-solana JTO:jito-governance-token RAY:raydium
CAKE:pancakeswap-token INJ:injective-protocol SEI:sei-network TIA:celestia
GRT:the-graph IMX:immutable-x STRK:starknet ZK:zksync KAIA:kaia
POL:polygon-ecosystem-token WLD:worldcoin-wld ARB:arbitrum OP:optimism
S:sonic-3 IP:story-2 BERA:berachain-bera PENGU:pudgy-penguins
FARTCOIN:fartcoin TRUMP:official-trump PUMP:pump-fun ASTER:aster-2 XPL:plasma
LDO:lido-dao RUNE:thorchain PYTH:pyth-network WIF:dogwifcoin
ENS:ethereum-name-service STX:blockstack KAVA:kava COMP:compound-governance-token
SNX:synthetix-network-token FET:fetch-ai GALA:gala SAND:the-sandbox
MANA:decentraland AXS:axie-infinity CHZ:chiliz FLOW:flow DYDX:dydx-chain
EGLD:elrond-erd-2 NEO:neo IOTA:iota MINA:mina ROSE:oasis-network
THETA:theta-token TFUEL:theta-fuel RPL:rocket-pool ZRO:layerzero
TWT:trust-wallet-token SFP:safepal BAT:basic-attention-token ZRX:0x
1INCH:1inch GNO:gnosis PENDLE:pendle MORPHO:morpho EIGEN:eigenlayer
LPT:livepeer AR:arweave AIOZ:aioz-network W:wormhole RSR:reserve-rights
ZIL:zilliqa ACH:alchemy-pay SUSHI:sushi CFX:conflux-token XDC:xdce-crowd-sale
STORJ:storj AERO:aerodrome-finance VIRTUAL:virtual-protocol GRASS:grass
IO:io-net HNT:helium IOTX:iotex SXP:swipe APE:apecoin MASK:mask-network
GMT:stepn NOT:notcoin DOGS:dogs HMSTR:hamster-kombat MOVE:movement
ME:magic-eden BLUR:blur LRC:loopring ZORA:zora LINEA:linea MON:monad
XEC:ecash
""".split())
ALIASES={"1000PEPE":"PEPE","1000SHIB":"SHIB","1000BONK":"BONK",
         "1000FLOKI":"FLOKI","1000XEC":"XEC"}

def normalize(rows):
    by_id={v:k for k,v in COINS.items()}
    result={}
    for row in rows:
        if not isinstance(row,dict): continue
        base=by_id.get(row.get("id"))
        if not base or str(row.get("symbol","")).upper()!=base: continue
        try:
            cap=float(row["market_cap"])
        except (KeyError,ValueError,TypeError): continue
        if isfinite(cap) and cap>0:
            result[base]=cap
    return result

def load(client,path:Path,now=None):
    """Refresh every six hours; disclose cached data, never use volume."""
    now=int(time.time()) if now is None else now
    old={}
    try:
        data=json.loads(path.read_text())
        if isinstance(data,dict):
            stamp=int(data["as_of"])
            caps={k:float(v) for k,v in data["caps"].items()
                  if k in COINS and isfinite(float(v)) and float(v)>0}
            if 0<=now-stamp<=MAX_AGE and len(caps)>=20 and {"BTC","ETH"}<=caps.keys():
                old={"caps":caps,"as_of":stamp}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        pass
    if old and now-old["as_of"]<TTL:
        return old["caps"],dict(source="CoinGecko",as_of=old["as_of"],status="cached")
    try:
        headers={}
        key=os.getenv("SR_COINGECKO_DEMO_KEY","").strip()
        if key: headers["x-cg-demo-api-key"]=key
        response=client.get(URL,params=dict(vs_currency="usd",ids=",".join(sorted(set(COINS.values()))),
                  order="market_cap_desc",per_page=250,page=1,sparkline="false"),headers=headers,timeout=20)
        response.raise_for_status()
        rows=response.json()
        if not isinstance(rows,list): raise ValueError("Invalid market cap payload")
        caps=normalize(rows)
        if len(caps)<20 or not {"BTC","ETH"}<=caps.keys():
            raise ValueError("Incomplete market cap data")
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(as_of=now,caps=caps),allow_nan=False))
        tmp.replace(path)
        return caps,dict(source="CoinGecko",as_of=now,status="fresh")
    except Exception as exc:
        LOG.warning("S/R market cap refresh failed: %s",type(exc).__name__)
        if old:
            return old["caps"],dict(source="CoinGecko",as_of=old["as_of"],status="stale")
        return {},dict(source="CoinGecko",as_of=None,status="unavailable")
