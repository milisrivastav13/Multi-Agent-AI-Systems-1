import requests

BASE = "http://127.0.0.1:8000"

DOCUMENTS = {
    "Infosys FY2026": "9f717755-de0b-49af-bd58-950c7be3232f",
    "Amazon FY2025": "7dde54d0-6af0-48e4-8c5b-22db8f064623",
    "Walmart FY2025": "fc0608c8-1050-4326-8aa5-bc476e75490b",
    "Microsoft FY2025": "ccdbddb6-70e4-4f49-bcce-45584024fc86",
}

QUESTIONS = [
    "What was the consolidated revenue for FY2025?",
    "What were the consolidated total assets for FY2025?",
    "What was the consolidated net profit for FY2025?",
    "What were the main business risks described in the annual report?",
    "What strategy or growth priorities does the company describe?",
]

def main():
    try:
        response = requests.get(BASE + "/health", timeout=10)
        print("Health:", response.status_code, response.text[:300])
        response.raise_for_status()
    except Exception as exc:
        print("Backend is not reachable. Start the API first:", exc)
        return

    for company, document_id in DOCUMENTS.items():
        print("\n" + "=" * 75)
        print(company)
        print("=" * 75)

        for question in QUESTIONS:
            payload = {
                "query": question,
                "document_id": document_id,
                "top_k": 10,
            }

            try:
                response = requests.post(
                    BASE + "/api/research/query",
                    json=payload,
                    timeout=120,
                )
                print("\nQUESTION:", question)
                print("HTTP:", response.status_code)

                if response.ok:
                    data = response.json()
                    print("ANSWER:", data.get("final_answer"))
                    print("CHUNKS:", data.get("chunk_count"))
                    print("ERRORS:", data.get("errors"))
                else:
                    print("ERROR:", response.text[:1000])

            except Exception as exc:
                print("REQUEST FAILED:", exc)

if __name__ == "__main__":
    main()
