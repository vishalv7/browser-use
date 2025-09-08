from flask import Flask, request, jsonify
import time
from datetime import datetime
from playwright.sync_api import sync_playwright
from orchestrator import run_orchestration
import logging

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

results_cache = {}

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({"status": "healthy", "timestamp": datetime.now().isoformat()})

@app.route('/track', methods=['POST'])
def track_booking():
    """Main tracking endpoint"""
    try:
        data = request.json
        booking_id = data.get('booking_id')
        force_fresh = data.get('force_fresh', False)
        
        if not booking_id:
            return jsonify({"error": "booking_id is required"}), 400
        
        start_time = time.time()
        if (not force_fresh) and booking_id in results_cache:
            cached = results_cache[booking_id]
            return jsonify({
                "success": True,
                "booking_id": booking_id,
                "voyage_number": cached["voyage_number"],
                "arrival_date": cached["arrival_date"],
                "execution_time": round(time.time() - start_time, 2),
                "used_cache": True,
                "timestamp": datetime.now().isoformat()
            })

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, args=[
                "--no-sandbox","--disable-dev-shm-usage","--disable-setuid-sandbox",
                "--no-first-run","--disable-blink-features=AutomationControlled"
            ], timeout=120000)
            context = browser.new_context(viewport={"width": 1920, "height": 1080})
            page = context.new_page()

            logger.info(f"api.track: start orchestration for {booking_id}")
            run_orchestration(page, booking_id, "http://seacargotracking.net")

            # After orchestration, run extraction using page content (simple regex, placeholder here)
            content = page.inner_text("body")[:10000]
            import re
            voyage = None
            m = re.search(r"[A-Z]{2,}\s+[A-Z]+\s+\d{4}[A-Z]?", content)
            if m:
                voyage = m.group(0)
            date = None
            d = re.search(r"\d{4}-\d{2}-\d{2}", content)
            if d:
                date = d.group(0)

            browser.close()

        if not (voyage and date):
            logger.info("api.track: extraction_failed")
            return jsonify({"success": False, "error": "extraction_failed"}), 500

        results_cache[booking_id] = {"voyage_number": voyage, "arrival_date": date}

        return jsonify({
            "success": True,
            "booking_id": booking_id,
            "voyage_number": voyage,
            "arrival_date": date,
            "execution_time": round(time.time() - start_time, 2),
            "used_cache": False,
            "timestamp": datetime.now().isoformat()
        })
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True) 