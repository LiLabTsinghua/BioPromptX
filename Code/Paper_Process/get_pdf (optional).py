import os
import time
import random
import re
import requests
import pandas as pd
from bs4 import BeautifulSoup
from Bio import Entrez
from tqdm import tqdm
from concurrent.futures import ProcessPoolExecutor, as_completed
from requests.exceptions import HTTPError

# ========================
# Basic configuration
# ========================
Entrez.email = "guozt23@mails.tsinghua.edu.cn"   # <- change to your own email

# ========================
# Utility functions
# ========================
def clean_filename(name):
    return re.sub(r'[<>:"/\\|?*]', '_', name)

# ========================
# PMC download
# ========================
def get_pmc_id(pmid):
    try:
        handle = Entrez.elink(dbfrom="pubmed", db="pmc", id=pmid)
        records = Entrez.read(handle)
        handle.close()

        linksets = records[0].get("LinkSetDb", [])
        if not linksets:
            return None

        pmc_id = linksets[0]["Link"][0]["Id"]
        return f"PMC{pmc_id}"
    except:
        return None


def download_pmc_pdf(pmc_id, file_path):
    url = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmc_id}/pdf/"
    try:
        r = requests.get(url, timeout=6)
        if r.status_code == 200:
            with open(file_path, "wb") as f:
                f.write(r.content)
            print(f"✅ PMC download success: {pmc_id}")
            return True
    except Exception as e:
        print(f"❌ PMC download failed: {pmc_id} | {e}")

    return False


# ========================
# Unpaywall download
# ========================
def get_doi_from_pmid(pmid):
    try:
        handle = Entrez.efetch(db="pubmed", id=pmid, retmode="xml")
        records = Entrez.read(handle)
        handle.close()

        ids = records["PubmedArticle"][0]["PubmedData"]["ArticleIdList"]
        for _id in ids:
            if _id.attributes.get("IdType") == "doi":
                return str(_id)
    except:
        return None
    return None


def get_oa_pdf_url(doi, email="your_email@example.com"):
    try:
        url = f"https://api.unpaywall.org/v2/{doi}?email={email}"
        resp = requests.get(url, timeout=6)
        data = resp.json()
        return data.get("best_oa_location", {}).get("url_for_pdf")
    except:
        return None


def download_pdf_from_url(url, file_path):
    try:
        r = requests.get(url, timeout=6)
        if r.status_code == 200 and "pdf" in r.headers.get("Content-Type", ""):
            with open(file_path, "wb") as f:
                f.write(r.content)
            print(f"✅ Unpaywall download success")
            return True
    except Exception as e:
        print(f"❌ Unpaywall download failed: {e}")

    return False


# ========================
# Worker: download a single PMID
# ========================
def download_one_pmid(pmid, save_dir):
    file_path = os.path.join(save_dir, clean_filename(pmid) + ".pdf")

    try:
        if os.path.exists(file_path):
            return pmid, "Success"

        doi = get_doi_from_pmid(pmid)

        pmc_id = get_pmc_id(pmid)
        if pmc_id and download_pmc_pdf(pmc_id, file_path):
            return pmid, "Success"

        if doi:
            oa_url = get_oa_pdf_url(doi)
            if oa_url and download_pdf_from_url(oa_url, file_path):
                return pmid, "Success"

        return pmid, "Failed"

    except Exception as e:
        print(f"❌ PMID {pmid} exception: {e}")
        return pmid, "Error"


# ========================
# Main function (multiprocessing concurrency)
# ========================
def download_pdfs_from_tsv_parallel(
    tsv_path,
    save_dir="./pdfs",
    log_path="./download_log.csv",
    max_workers=4
):
    os.makedirs(save_dir, exist_ok=True)

    # --- Existing log ---
    processed_pmids = set()
    if os.path.exists(log_path):
        old_log = pd.read_csv(log_path)
        processed_pmids = set(old_log["PMID"].astype(str))

    # --- Read TSV ---
    df = pd.read_csv(tsv_path, sep="\t")
    pubmed_ids = set()

    for ids in df["PubMed_IDs"].dropna():
        for pmid in str(ids).split(","):
            pmid = pmid.strip()
            if pmid.isdigit():
                pubmed_ids.add(pmid)

    pubmed_ids = sorted(pubmed_ids)
    pubmed_ids = [p for p in pubmed_ids if p not in processed_pmids]

    print(f"📌 Number of PMIDs to download: {len(pubmed_ids)}")

    results = []

    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(download_one_pmid, pmid, save_dir): pmid
            for pmid in pubmed_ids
        }

        for future in tqdm(as_completed(futures), total=len(futures), desc="Concurrent PDF download"):
            pmid, status = future.result()
            results.append({"PMID": pmid, "Status": status})

            # Write log from the main process (safe)
            pd.DataFrame(results).to_csv(log_path, index=False)

            # Rate limiting to avoid being blocked
            time.sleep(random.uniform(0.2, 0.5))

    print("🎉 Concurrent download finished! Log written to:", log_path)


# ========================
# Entry point (required)
# ========================
if __name__ == "__main__":
    download_pdfs_from_tsv_parallel(
        tsv_path="uniprot_KP_uniprot_pubmed.tsv",
        save_dir="./pdfs_uniprot",
        log_path="./download_log_uniprot.csv",
        max_workers=2
    )
