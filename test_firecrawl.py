import os
from firecrawl import FirecrawlApp
from pprint import pprint

# Ensure you have set this in your terminal or .env
# os.environ["FIRECRAWL_API_KEY"] = "fc-your-test-key-here"

def test_gem_scraping():
    print("Initializing Firecrawl...")
    try:
        app = FirecrawlApp(api_key=os.environ.get("FIRECRAWL_API_KEY"))
    except Exception as e:
        print(f"Failed to initialize: {e}")
        return

    # GeM's public bid portal — notoriously heavily protected
    target_url = 'https://bidplus.gem.gov.in/all-bids'
    
    print(f"Attempting to scrape: {target_url}")
    print("Waiting for response (this may take 10-30 seconds if it's bypassing challenges)...")
    
    try:
        # We request Markdown to see if it successfully renders the bid tables
        scrape_result = app.scrape_url(
            target_url,
            params={
                'formats': ['markdown'],
                # Optional: Wait for the dynamic bid tables to render via React/Angular
                'waitFor': 5000 
            }
        )
        
        markdown_content = scrape_result.get('markdown', '')
        
        print("\n--- SCRAPE SUCCESSFUL ---")
        print(f"Retrieved {len(markdown_content)} characters.")
        
        # Print the first 1000 characters to verify if we got actual data or a CAPTCHA page
        print("\n--- CONTENT PREVIEW ---")
        print(markdown_content[:1000])
        print("...\n")
        
        if "Access Denied" in markdown_content or "captcha" in markdown_content.lower():
            print("⚠️ WARNING: Firecrawl was blocked by GeM's WAF/CAPTCHA.")
        elif "Bid Number" in markdown_content or "Items" in markdown_content:
            print("✅ SUCCESS: Firecrawl successfully extracted the bid table!")
        else:
            print("❓ UNKNOWN: Review the output above to see what was captured.")
            
    except Exception as e:
        print(f"\n❌ SCRAPE FAILED:")
        print(str(e))

if __name__ == "__main__":
    test_gem_scraping()