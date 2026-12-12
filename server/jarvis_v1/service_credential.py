"""Round Q03 - credenziale ESPLICITA con cui un servizio ottiene un'ammissione FRESCA a ogni richiesta (collegamento isolato della delega ai percorsi di ammissione).

Non e' una nuova identita': incapsula SOLO il segreto della delega (emessa da `service_delegation.issue`, da una sessione dell'owner) e il negozio delle deleghe.
Ogni `admit()` rilegge e RIVERIFICA tutto (scadenza, revoca, claim, tentativo, fonti): una delega revocata o scaduta ferma la richiesta successiva, senza
bisogno di riavviare il servizio. La credenziale:
  * non si ricava dall'ambiente, da etichette o da metadati: chi la costruisce la passa esplicitamente (la FONTE del segreto e' una decisione dell'owner, qui non fissata);
  * non mostra mai il segreto (repr/str), non si copia e non si serializza;
  * senza credenziale il servizio resta BLOCCATO (nessun ripiego su `owner`).
Nessuna attivazione produttiva: nessun modulo la costruisce da solo (regola statica verificata da test_round_r_delegation_qualification).
LIMITE DICHIARATO (Round R): e' un segreto AL PORTATORE. Chi possiede l'oggetto possiede la delega: NON e' un deposito autenticato del servizio
ne' un'identita' del processo. Il deposito/l'autenticazione del servizio e la fonte del segreto sono una decisione dell'Owner e vanno attestati
prima di qualunque attivazione."""
from __future__ import annotations

from typing import Iterable

from . import service_delegation as sd

DEFAULT_KINDS = ("vault", "skills", "legacy_index")


class ServiceCredential:
    __slots__ = ("_store", "_secret", "_queue", "_kinds", "_alts")

    def __init__(self, store: "sd.DelegationStore", secret: str, *, queue=None, kinds: Iterable[str] = DEFAULT_KINDS, alternative_paths: Iterable = ()):
        if not isinstance(store, sd.DelegationStore):
            raise TypeError("store must be a DelegationStore")
        if not isinstance(secret, str) or not secret:
            raise ValueError("a non-empty delegation secret is required")
        object.__setattr__(self, "_store", store)
        object.__setattr__(self, "_secret", secret)
        object.__setattr__(self, "_queue", queue)
        object.__setattr__(self, "_kinds", tuple(kinds))
        object.__setattr__(self, "_alts", tuple(alternative_paths))

    def admit(self, *, now: float | None = None):
        """Ammissione FRESCA (AdmittedPrincipal di classe `service_delegate`) oppure `AdmissionDenied(reason)`. Mai un ripiego."""
        return sd.admit_from_delegation(self._store, self._secret, queue=self._queue, kinds=self._kinds, alternative_paths=self._alts, now=now)

    def __setattr__(self, name, value):
        raise AttributeError("ServiceCredential is immutable")

    def __repr__(self):
        return "ServiceCredential(<secret not shown>)"

    __str__ = __repr__

    def __copy__(self):
        raise TypeError("ServiceCredential cannot be copied")

    def __deepcopy__(self, memo):
        raise TypeError("ServiceCredential cannot be copied")

    def __reduce__(self):
        raise TypeError("ServiceCredential cannot be serialized")
