//+------------------------------------------------------------------+
//|  NXS_TrailingATR.mqh - Dynamic ATR-based trailing stop            |
//|  Replaces simple step trailing with: SL = price - k*ATR(now)      |
//+------------------------------------------------------------------+
#ifndef __NXS_TRAILING_ATR_MQH__
#define __NXS_TRAILING_ATR_MQH__

// Il percorso multi-TF ripristina gli handle del TF di ingresso (M15 di
// default) prima della gestione posizioni. Usare direttamente g_atr qui
// applicava quindi un trailing M15 anche a trade H4/D1. Cache minima per TF:
// il valore chiuso cambia soltanto all'apertura di una nuova barra del TF.
#define NXS_TRAIL_ATR_TF_CACHE 16
ENUM_TIMEFRAMES g_nxsTrailAtrTF[NXS_TRAIL_ATR_TF_CACHE];
datetime        g_nxsTrailAtrBar[NXS_TRAIL_ATR_TF_CACHE];
double          g_nxsTrailAtrValue[NXS_TRAIL_ATR_TF_CACHE];
int             g_nxsTrailAtrCount = 0;

double NXS_TrailATRForTF(ENUM_TIMEFRAMES tf){
   if(tf == PERIOD_CURRENT) tf = (ENUM_TIMEFRAMES)InpTFEntry;
   int slot = -1;
   for(int i = 0; i < g_nxsTrailAtrCount; i++){
      if(g_nxsTrailAtrTF[i] == tf){ slot = i; break; }
   }
   if(slot < 0){
      if(g_nxsTrailAtrCount >= NXS_TRAIL_ATR_TF_CACHE) return 0.0;
      slot = g_nxsTrailAtrCount++;
      g_nxsTrailAtrTF[slot] = tf;
      g_nxsTrailAtrBar[slot] = 0;
      g_nxsTrailAtrValue[slot] = 0.0;
   }
   datetime curBar = iTime(g_sym, tf, 0);
   if(curBar > 0 && curBar == g_nxsTrailAtrBar[slot] &&
      g_nxsTrailAtrValue[slot] > 0)
      return g_nxsTrailAtrValue[slot];

   int h = NXS_iATR(g_sym, tf, InpATR_Period);
   if(h == INVALID_HANDLE) return 0.0;
   double values[]; ArraySetAsSeries(values, true);
   if(CopyBuffer(h, 0, 1, 1, values) <= 0 || values[0] <= 0) return 0.0;
   g_nxsTrailAtrBar[slot] = curBar;
   g_nxsTrailAtrValue[slot] = values[0];
   return values[0];
}

void NXS_TrailATR(){
   if(!InpUseAtrTrail) return;
   double kGlobal = InpAtrTrailMult;
   if(kGlobal <= 0) kGlobal = 1.5;
   double act = (InpAtrTrailActivateATR > 0) ? InpAtrTrailActivateATR : 0.5; // v2.4.4: soglia d'attivazione tunabile

   for(int i = PositionsTotal()-1; i >= 0; i--){
      ulong t = PositionGetTicket(i);
      if(t == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != g_sym) continue;
      long mg = (long)PositionGetInteger(POSITION_MAGIC);
      if(!IsNexusMagic(mg)) continue;
      long ptype = PositionGetInteger(POSITION_TYPE);
      double open  = PositionGetDouble(POSITION_PRICE_OPEN);
      double curSL = PositionGetDouble(POSITION_SL);
      double curTP = PositionGetDouble(POSITION_TP);

      // L'intento e' l'autorita' per la strategia; il commento e' soltanto
      // fallback per posizioni legacy. Da quel nome deriva il TF del profilo.
      string stratName = "";
      SNxsIntent pIntent;
      if(NXS_Intent_ByPosition((ulong)PositionGetInteger(POSITION_IDENTIFIER),
                              pIntent))
         stratName = pIntent.strategy;
      if(stratName == ""){
         string cmLegacy = PositionGetString(POSITION_COMMENT);
         string ppLegacy[];
         int nLegacy = StringSplit(cmLegacy, '|', ppLegacy);
         if(nLegacy >= 2) stratName = ppLegacy[1];
      }
      ENUM_TIMEFRAMES atrTF = (ENUM_TIMEFRAMES)InpTFEntry;
      if(InpUseStrategyProfiles && stratName != ""){
         ENUM_TIMEFRAMES profileTF = NXS_Profile_TF(stratName);
         if(profileTF != PERIOD_CURRENT) atrTF = profileTF;
      }
      double atrNow = NXS_TrailATRForTF(atrTF);
      if(atrNow <= 0) atrNow = g_atr;  // fallback degradato, mai valore inventato
      if(atrNow <= 0) continue;

      // v2.4.5 — larghezza trail PER-STRATEGIA (dal commento: prefix|strat|score).
      // Le trend/continuazione corrono (2.5), le mean-reversion prendono profitto
      // presto (1.5). Fallback al globale se la strategia non ha un valore.
      double k    = kGlobal;
      double actK = act;   // soglia d'attivazione globale (v2.4.7: attivazione
                           // per-strategia rimossa - in v2.4.6 dava netto piu' basso)
      if(InpUseStrategyProfiles){
         string cm = PositionGetString(POSITION_COMMENT);
         string pp[]; int npp = StringSplit(cm, '|', pp);
         if(npp >= 2 && StringLen(pp[1]) > 0){
            // 25/08 - alcune strategie (ADX_RSI/FVG_MIT/OTE_CONT) rendono
            // peggio con QUALUNQUE larghezza di trailing rispetto al
            // target fisso gia' in uso - senza questo controllo un
            // TrailK<=0 ricadrebbe comunque sul trailing globale invece
            // di restare disattivato. Vedi NXS_Profile_TrailForceOff().
            if(NXS_Profile_TrailForceOff(pp[1])) continue;
            double pk = NXS_Profile_TrailK(pp[1]);
            if(pk > 0) k = pk;   // solo la LARGHEZZA e' per-strategia (v2.4.5, vincente)
         }
      }

      if(ptype == POSITION_TYPE_BUY){
         double bid = SymbolInfoDouble(g_sym, SYMBOL_BID);
         // only trail once in profit by at least `act` ATR (v2.4.4: era 0.5 fisso)
         if(bid - open < actK * atrNow) continue;
         double newSL = NormPrice(bid - k * atrNow);
         if(newSL > curSL + 0.1 * g_point && newSL < bid){
            NXS_PM_ProposeModify(t, newSL, curTP, 40, "ATR_TRAILING", "dynamic ATR trail");
         }
      } else if(ptype == POSITION_TYPE_SELL){
         double ask = SymbolInfoDouble(g_sym, SYMBOL_ASK);
         if(open - ask < actK * atrNow) continue;
         double newSL = NormPrice(ask + k * atrNow);
         if((curSL == 0 || newSL < curSL - 0.1 * g_point) && newSL > ask){
            NXS_PM_ProposeModify(t, newSL, curTP, 40, "ATR_TRAILING", "dynamic ATR trail");
         }
      }
   }
}

#undef NXS_TRAIL_ATR_TF_CACHE
#endif
