"""Crea il DATA_TRANSFER_MANIFEST (formato di `chart-authority install-store`) da uno store REALE gia' costruito, SENZA modificare lo store ne' trasferire nulla.

  python tools/make_transfer_manifest.py --store <store> --dataset DUKASCOPY_XAUUSD_PHASE7 --out transfer_manifest.json

Elenca solo i file del dataset indicato (percorsi relativi alla cartella `store`, hash e byte). Stampa l'sha256 del manifest da passare a `--manifest-sha256`.
Il manifest contiene SOLO nomi e hash (nessun dato di mercato) ed e' quindi pubblicabile; lo store no.
"""
import argparse, hashlib, json, os, sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True); ap.add_argument("--dataset", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    root = os.path.join(a.store, a.dataset)
    files, total = [], 0
    for b, _, fs in os.walk(root):
        for f in sorted(fs):
            p = os.path.join(b, f)
            d = open(p, "rb").read()
            files.append({"source_relative": os.path.relpath(p, a.store).replace("\\", "/"), "bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()})
            total += len(d)
    files.sort(key=lambda x: x["source_relative"])
    man_raw = open(os.path.join(root, "manifest.json"), "rb").read()
    manifest = {"kind": "DATA_TRANSFER_MANIFEST", "synthetic": False, "files": files, "file_count": len(files), "total_bytes": total,
                "dataset": {"dataset_id": a.dataset, "manifest_sha256": hashlib.sha256(man_raw).hexdigest()}}
    raw = json.dumps(manifest, indent=1).encode()
    open(a.out, "wb").write(raw)
    print(json.dumps({"files": len(files), "total_bytes": total, "dataset_manifest_sha256": manifest["dataset"]["manifest_sha256"], "transfer_manifest_sha256": hashlib.sha256(raw).hexdigest()}))


if __name__ == "__main__":
    sys.exit(main())
