//+------------------------------------------------------------------+
//| NXS_EdgeBook.mqh                                                   |
//| Credit-safe book mode for the live EA.                             |
//|                                                                     |
//| This is NOT a claim of validated economic edge. Registry and Phase |
//| 7 still say Production = NO-GO. The book only enforces the research |
//| shortlist and hard-denies FAILED / DEFECT_BLOCKED opens outside     |
//| Research Mode isolation.                                            |
//|                                                                     |
//| Shortlist source: docs/EDGE_CREDIT_SAFE_OPERATING_LOOP_V1.md        |
//| Deny source: contracts/edge-validation-registry.json                |
//+------------------------------------------------------------------+
#ifndef __NXS_EDGEBOOK_MQH__
#define __NXS_EDGEBOOK_MQH__

#include <NEXUS_v1\NXS_AccountGuard.mqh>   // classificazione dell'ambiente (TESTER/DEMO/CONTEST/LIVE/UNKNOWN)

bool NXS_EdgeBook_IsShortlist(const string name){
   return (name == "FVG_CONT"
        || name == "LIQ_SWEEP"
        || name == "ORDER_BLOCK"
        || name == "BREAKOUT_ACC"
        || name == "Z_SCORE_BREAKOUT"
        || name == "EMA_PULLBACK");
}

// Hard deny even in FULL: scientific FAILED or DEFECT_BLOCKED that must not
// open new exposure unless Research Mode is intentionally isolating them.
bool NXS_EdgeBook_IsHardDenied(const string name){
   return (name == "MACD"
        || name == "RSI_DIV"
        || name == "CRT"
        || name == "BB_SQUEEZE"
        || name == "TSI"
        || name == "SH_BMS_RTO"
        || name == "SH_BMS_RTO_V2"
        || name == "SILVER_BULLET");
}

string NXS_EdgeBook_DenyReason(const string name){
   if(InpBookMode == NXS_BOOK_EDGE_SHORTLIST && !NXS_EdgeBook_IsShortlist(name))
      return "edge_book_excluded:" + name;
   if(NXS_EdgeBook_IsHardDenied(name))
      return "edge_book_hard_denied:" + name;
   return "";
}

// Research Mode may isolate a denied name on purpose, but only where no real
// money or ranking is at stake. VEGETA review of 26140134cf: the previous
// `if(InpResearchMode) return true` was not tied to the environment, so a
// copied .set on a LIVE/CONTEST/unidentified account re-enabled FAILED and
// DEFECT_BLOCKED strategies. Now: Strategy Tester/optimization yes; DEMO only
// with InpResearchDemoAuthorized; LIVE, CONTEST and UNKNOWN never (fail-closed).
// Uses inputs directly so this header can load before NXS_Globals.mqh.
// Identity is stratName, never the STRAT_* enum.
// F01 (VEGETA 24fbb850e7): l'ambiente non protegge solo l'override delle strategie negate ma l'INTERA
// modalita'. NXS_ResearchEnvAllowed e NXS_ResearchModeEffective sono l'UNICO punto che decide:
// NXS_IsResearchMode() (protezioni, rischio, RiskShield, lotto, uscite), il preflight di OnInit,
// l'override dell'EdgeBook e la telemetria passano da qui, mai dal flag grezzo InpResearchMode.
// Il controllo e' rifatto a ogni chiamata: se il conto o l'ambiente cambiano la modalita' decade da sola
// (tornano le protezioni complete) e il cambio viene registrato una volta.
bool NXS_ResearchEnvAllowed(){
   string mode = NXS_AccountModeName();
   if(mode == "TESTER") return true;
   if(mode == "DEMO")   return InpResearchDemoAuthorized;
   return false;   // LIVE, CONTEST, UNKNOWN: sempre negato
}

bool NXS_ResearchModeEffective(){
   if(!InpResearchMode) return false;
   bool ok = NXS_ResearchEnvAllowed();
   static int  s_lastState = -1;
   static long s_lastLogin = -1;
   long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
   int  state = ok ? 1 : 0;
   if(state != s_lastState || login != s_lastLogin){
      s_lastState = state; s_lastLogin = login;
      PrintFormat("[RESEARCH][ENV] ambiente=%s ResearchMode richiesto=true effettivo=%s",
                  NXS_AccountModeName(), ok ? "true" : "false");
   }
   return ok;
}

bool NXS_EdgeBook_ResearchOverrideAllowed(){
   return NXS_ResearchModeEffective();
}

bool NXS_EdgeBook_Allows(const string name){
   if(NXS_EdgeBook_ResearchOverrideAllowed()) return true;
   if(InpBookMode == NXS_BOOK_EDGE_SHORTLIST)
      return NXS_EdgeBook_IsShortlist(name);
   return !NXS_EdgeBook_IsHardDenied(name);
}

bool NXS_EdgeBook_Preflight(){
   if(InpBookMode != NXS_BOOK_EDGE_SHORTLIST) return true;
   if(InpDataCollectionMode){
      Print("[EDGE_BOOK][FATAL] InpDataCollectionMode incompatibile con "
            "NXS_BOOK_EDGE_SHORTLIST (aprirebbe strategie fuori shortlist)");
      return false;
   }
   if(InpUseInstitutionalCore){
      Print("[EDGE_BOOK][FATAL] InpUseInstitutionalCore incompatibile con "
            "NXS_BOOK_EDGE_SHORTLIST");
      return false;
   }
   if(!InpUseStrategyProfiles){
      Print("[EDGE_BOOK][FATAL] NXS_BOOK_EDGE_SHORTLIST richiede "
            "InpUseStrategyProfiles=true");
      return false;
   }
   // PRESET_MVP_v206 (=4) forces Silver Bullet / SH_BMS_RTO — conflicts with
   // the credit-safe shortlist. Fail closed rather than silently diverge.
   if(InpRiskProfile == 4){
      Print("[EDGE_BOOK][FATAL] InpRiskProfile=PRESET_MVP_v206 incompatibile con "
            "NXS_BOOK_EDGE_SHORTLIST (MVP riattiva strategie defect-blocked)");
      return false;
   }
   if(InpStrat_MACD || InpStrat_RSI_DIV || InpStrat_TSI || InpStrat_BB_SQUEEZE
      || InpStrat_SH_BMS_RTO || InpStrat_SH_BMS_RTO_V2 || InpStrat_SilverBullet
      || InpUseStrat_CRT || InpUseStructReact
      || InpStrat_SAR || InpStrat_LONDON_BO || InpStrat_ICHIMOKU){
      Print("[EDGE_BOOK][WARN] toggles outside shortlist are still true; "
            "collector/open gates will ignore them in EDGE_SHORTLIST");
   }
   Print("[EDGE_BOOK] mode=EDGE_SHORTLIST "
         "allow=FVG_CONT,LIQ_SWEEP,ORDER_BLOCK,BREAKOUT_ACC,Z_SCORE_BREAKOUT,EMA_PULLBACK "
         "note=credit-safe book, not validated production edge");
   return true;
}

#endif // __NXS_EDGEBOOK_MQH__
