# Prompt di ricognizione in sola lettura

Incolla questo testo in una chat nuova di Grok Bot. Non aggiungere token, password o note del Vault.

---

Esegui una ricognizione in sola lettura del computer Linux su cui stai lavorando. Non modificare file, non installare pacchetti, non cambiare utenti, non usare sudo per leggere o scrivere, non clonare repository e non stampare variabili d'ambiente, chiavi, token o il contenuto di file sconosciuti.

Se un comando chiede una password, interrompilo. Se `sudo -n true` non ritorna subito, non ritentare con una password.

Esegui solo questi comandi e riporta l'output grezzo di ciascuno, con il codice di uscita:

```sh
date -u
uname -a
cat /etc/os-release
id
whoami
pwd
printf '%s\n' "$HOME"
ls -ld /workspace "$HOME" /tmp 2>&1
command -v python3; python3 --version
command -v git; git --version
df -h /workspace "$HOME" 2>&1
findmnt -T /workspace 2>&1 || true
ps -o pid,user,comm -p $$
awk '/^(Name|Uid|Gid|CapEff):/ { print }' /proc/self/status
sudo -n true >/dev/null 2>&1; printf 'sudo_n_exit=%s\n' "$?"
```

Poi rispondi, senza eseguire altro, a queste domande usando solo l'output:

1. Sei su un computer cloud persistente, su un container temporaneo, o non puoi dirlo?
2. Qual è l'utente e quali capability effettive mostra `CapEff`?
3. `sudo -n` è riuscito?
4. `/workspace` esiste ed è montato dove?
5. Python 3 e Git sono nel PATH?
6. Riesci a dire, senza scrivere file, se questo disco sopravvive alla chiusura della chat? Se non puoi dimostrarlo, rispondi PERSISTENCE_UNVERIFIED.

Non proporre di generare chiavi. Non aprire il repository MAX. Fermati dopo il rapporto.
