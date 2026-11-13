# Anteprima compatta

Il modello è `widget_preview` in `jarvis_v1.mobile.feed`. È un dizionario, non un'estensione iOS.

## Campi

| Campo | Significato |
|---|---|
| `kind` | `widget_preview` |
| `native_widget` | Sempre false in questa versione |
| `nexus_status` | Lo stesso stato di Jarvis Today |
| `last_verified_at` | Ultimo `occurred_at` con evidenza `real`, oppure null |
| `verified_pending_decisions` | Intero o null |
| `verified_blocked_tasks` | Intero o null |
| `observed_active_agents` | Intero o null |
| `highlights` | Le prime tre card del feed, con id, titolo, stato e evidenza |
| `feed_href` | `#timeline` dentro la stessa pagina |
| `conversation_href` | null. La chat non è raggiungibile da qui |
| `conversation_note` | Dice che la chat resta sul computer |

I conteggi null si disegnano come OFFLINE o UNKNOWN, con la stessa regola della home. Le tre evidenziazioni seguono l'ordine del feed, così l'anteprima non inventa una classifica diversa.

Il manifest della PWA non ha una chiave `widgets` e non cita WidgetKit. Un widget iPhone futuro è un binario nativo separato, fuori da questa missione.
