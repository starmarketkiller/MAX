# Specifica dell'interfaccia

14 novembre 2026, Europe/Rome. Prototipo statico, italiano, per un viewport da iPhone e per i browser moderni.

## Sistema visivo

Tema scuro OLED: sfondo `#020617`, superfici `#0F172A`, testo `#F8FAFC`, testo secondario `#CBD5E1`, bordo `#334155`, focus `#38BDF8`. Il verde `#22C55E` compare solo nell'icona. I caratteri sono Segoe UI e Cascadia Code, già sul computer: il caricamento dei font Fira da rete non è stato aggiunto.

Vincoli applicati: testo base 16px, contrasto del testo secondario sopra 4.5:1, bersagli da almeno 44px, focus visibile, niente emoji come icone, `prefers-reduced-motion`, viewport `width=device-width` e `viewport-fit=cover`.

## Schermate

1. **Jarvis Today.** Stato generale, ultimo aggiornamento con etichetta verificata, decisioni in attesa, task bloccate, agenti attivi osservati, avvisi critici, stato di ogni fonte.
2. **Priority Inbox.** Card con banda di priorità fino a 6.
3. **Timeline.** Le sette tipologie, con filtri Tutto, NEXUS, Jarvis, Agenti, Task, Decisioni, Avvisi, Completati, più non letti, in attesa del proprietario e prioritari.
4. **Anteprima compatta.** Stesso snapshot del feed. Dichiara che non installa un widget iPhone.
5. **Parla con Jarvis.** Il pulsante è disabilitato e dice «Voce non disponibile». Il testo indica la chat sul computer. Non c'è una chiamata a microfono.

## Conteggi

Un numero appare solo per osservazioni fresche con evidenza `real`, e solo se tutte le fonti della proiezione sono online. Se una fonte è offline o sconosciuta, il riquadro mostra OFFLINE o UNKNOWN. Lo zero è riservato al caso in cui le fonti ci sono e il conteggio verificato è davvero zero. Nella fixture di dimostrazione la coda è offline, quindi i riquadri mostrano OFFLINE.

## Card

Ogni card ha titolo, sintesi, tipo, stato di presentazione, progetto, evidenza, fonte e orario in Europe/Rome. Il dettaglio aggiunge la prossima azione, il limite e il riferimento. Una proposta mostra «Proposta non eseguibile» su un controllo disabilitato. Un completamento dichiarato solo dall'agente è etichettato come tale.

I non letti stanno in `sessionStorage` e contengono solo gli `event_id`.
