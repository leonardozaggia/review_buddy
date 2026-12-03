"""
AI-powered filter for papers based on abstract content.

This script loads papers from the previous search step, applies AI-based filters
using local Ollama LLM to analyze abstracts, and saves the filtered results.

CUSTOMIZE YOUR FILTERS BELOW - Edit the settings in the CONFIG section.

Usage:
    python 02_abstract_filter_AI.py

Requirements:
    - Ollama installed with model pulled (e.g., llama3.1)
    - Ollama server running (starts automatically in SLURM job)

Output (in search.output_dir from config.yaml, default results/):
    - papers_filtered_ai.csv - Filtered papers
    - references_filtered_ai.bib - Filtered bibliography
    - manual_review_ai.csv - Papers flagged for manual review
    - filtered_out_ai/ - Papers removed by each filter
    - ai_filtering_log_*.json - Detailed decision log
"""

import logging
import os
import sys
import requests

from src.ai_abstract_filter import AIAbstractFilter
from src.llm_client import OllamaClient
from src.utils import load_papers_from_bib, save_papers_csv, save_papers_bib
from src.settings import load_settings


# ============================================================================
# CONFIGURATION
# ============================================================================
# All AI-filter settings live in config.yaml (see config.example.yaml) under
# `ai_filter:` - model, Ollama URL, confidence threshold, and the natural-
# language filter prompts. Edit that file, not this script.
# ============================================================================

_SETTINGS = load_settings()
_AI = _SETTINGS.ai_filter

AI_CONFIG = {
    # OLLAMA_MODEL env var overrides the config value (handy on HPC/SLURM)
    'model': os.getenv('OLLAMA_MODEL', _AI.get('model', 'gemma3:4b')),
    'ollama_url': os.getenv('OLLAMA_URL', _AI.get('ollama_url', 'http://localhost:11434')),
    'temperature': _AI.get('temperature', 0.1),
    'retry_attempts': _AI.get('retry_attempts', 3),
    'cache_responses': _AI.get('cache_responses', True),
    'confidence_threshold': _AI.get('confidence_threshold', 0.5),
    'structured_output': _AI.get('structured_output', True),
    'max_workers': _AI.get('max_workers', 1),
}

# {filter_name: {enabled, prompt, description}}
FILTERS_CONFIG = _AI.get('filters', {})


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def main():
    """Main AI filtering workflow"""
    
    logger.info("="*70)
    logger.info("AI-POWERED ABSTRACT FILTERING (LOCAL OLLAMA)")
    logger.info("="*70)
    
    # Setup paths
    # Same directory step 1 wrote to (search.output_dir in config.yaml)
    results_dir = _SETTINGS.results_dir
    bib_file = results_dir / "references.bib"
    filtered_dir = results_dir / "filtered_out_ai"

    # Check if input file exists
    if not bib_file.exists():
        logger.error(f"Input file not found: {bib_file}")
        logger.error("Please run 01_fetch_metadata.py first")
        return 1

    filtered_dir.mkdir(parents=True, exist_ok=True)
    
    # Check if Ollama server is reachable
    logger.info(f"\nChecking Ollama server at {AI_CONFIG['ollama_url']}...")
    try:
        response = requests.get(f"{AI_CONFIG['ollama_url']}/api/tags", timeout=5)
        response.raise_for_status()
        logger.info("✓ Ollama server is running")
    except requests.exceptions.ConnectionError:
        logger.error(f"✗ Cannot connect to Ollama server at {AI_CONFIG['ollama_url']}")
        logger.error("\nTo fix this:")
        logger.error("  1. Make sure Ollama is installed: https://ollama.ai")
        logger.error("  2. Start the Ollama server: ollama serve")
        logger.error("  3. Re-run this script")
        return 1
    except requests.exceptions.Timeout:
        logger.error(f"✗ Ollama server at {AI_CONFIG['ollama_url']} is not responding")
        logger.error("Check if the server is running: ollama serve")
        return 1
    except Exception as e:
        logger.warning(f"Could not verify Ollama server status: {e}")
        logger.warning("Continuing anyway...")
    
    # Load papers
    logger.info(f"\nLoading papers from {bib_file}...")
    papers = load_papers_from_bib(bib_file)
    
    if not papers:
        logger.error("No papers loaded. Exiting.")
        return 1
    
    logger.info(f"Loaded {len(papers)} papers")
    
    # Initialize Ollama client
    logger.info("\nInitializing Ollama client...")
    logger.info(f"Model: {AI_CONFIG['model']}")
    logger.info(f"Ollama URL: {AI_CONFIG['ollama_url']}")
    logger.info(f"Confidence threshold: {AI_CONFIG['confidence_threshold']}")
    
    cache_dir = results_dir / "ai_cache" if AI_CONFIG['cache_responses'] else None
    
    try:
        llm_client = OllamaClient(
            model=AI_CONFIG['model'],
            base_url=AI_CONFIG['ollama_url'],
            temperature=AI_CONFIG['temperature'],
            cache_dir=cache_dir,
            retry_attempts=AI_CONFIG['retry_attempts'],
            structured_output=AI_CONFIG['structured_output']
        )
    except Exception as e:
        logger.error(f"Failed to initialize Ollama client: {e}")
        return 1
    
    # Create AI filter
    ai_filter = AIAbstractFilter(
        llm_client=llm_client,
        confidence_threshold=AI_CONFIG['confidence_threshold'],
        log_decisions=True,
        log_dir=results_dir,
        max_workers=AI_CONFIG['max_workers']
    )
    
    # Log enabled filters
    enabled = [name for name, cfg in FILTERS_CONFIG.items() if cfg.get('enabled', True)]
    logger.info(f"\nFilters enabled: {', '.join(enabled)}")
    for name in enabled:
        logger.info(f"  - {name}: {FILTERS_CONFIG[name]['description']}")
    
    # Apply filters
    logger.info("\n" + "="*70)
    logger.info("APPLYING AI FILTERS")
    logger.info("="*70 + "\n")
    
    results = ai_filter.apply_all_filters(papers, FILTERS_CONFIG)
    
    kept_papers = results['kept']
    filtered_papers = results['filtered']
    manual_review = results['manual_review']
    summary = results['summary']
    
    # Print summary
    logger.info("\n" + "="*70)
    logger.info("AI FILTERING SUMMARY")
    logger.info("="*70)
    logger.info(f"Initial papers:        {summary['initial_count']}")
    logger.info(f"Papers kept:           {summary['final_count']}")
    logger.info(f"Papers filtered out:   {summary['total_filtered']}")
    logger.info(f"Manual review needed:  {summary['manual_review_count']}")
    logger.info(f"Retention rate:        {summary['final_count']/summary['initial_count']*100:.1f}%")
    
    logger.info("\nBreakdown by filter:")
    for filter_name, count in summary['filtered_by_category'].items():
        logger.info(f"  - {filter_name:20s}: {count:4d} papers")
    
    logger.info("\nOllama Usage:")
    api_stats = summary['api_stats']
    logger.info(f"  - Model calls made:    {api_stats['api_calls']}")
    logger.info(f"  - Cache hits:          {api_stats['cache_hits']}")
    logger.info(f"  - Failed calls:        {api_stats['failed_calls']}")
    logger.info(f"  - Cache hit rate:      {api_stats['cache_hit_rate']}")
    logger.info(f"  - Model used:          {api_stats['model']}")
    
    # Save filtered papers
    logger.info("\n" + "="*70)
    logger.info("SAVING RESULTS")
    logger.info("="*70)
    
    # Save kept papers
    save_papers_csv(kept_papers, results_dir / "papers_filtered_ai.csv")
    save_papers_bib(kept_papers, results_dir / "references_filtered_ai.bib")
    logger.info(f"Saved {len(kept_papers)} kept papers")
    
    # Save manual review papers
    if manual_review:
        save_papers_csv(manual_review, results_dir / "manual_review_ai.csv")
        logger.info(f"Saved {len(manual_review)} papers for manual review")
    
    # Save filtered out papers by category
    for filter_name, papers_list in filtered_papers.items():
        if papers_list:
            csv_file = filtered_dir / f"{filter_name}.csv"
            save_papers_csv(papers_list, csv_file)
            logger.info(f"Saved {len(papers_list)} {filter_name} papers to {csv_file}")
    
    logger.info("\n" + "="*70)
    logger.info("AI FILTERING COMPLETE!")
    logger.info("="*70)
    logger.info(f"\nFiltered results saved to:")
    logger.info(f"  - {results_dir / 'papers_filtered_ai.csv'}")
    logger.info(f"  - {results_dir / 'references_filtered_ai.bib'}")
    
    if manual_review:
        logger.info(f"\nManual review needed:")
        logger.info(f"  - {results_dir / 'manual_review_ai.csv'}")
    
    logger.info(f"\nFiltered out papers saved to: {filtered_dir}/")
    logger.info(f"Decision log saved to: {results_dir}/ai_filtering_log_*.json")
    
    logger.info("\nNext step:")
    logger.info("  1. Review papers in manual_review_ai.csv")
    logger.info("  2. Run scripts/compare_filters.py to compare with keyword filtering")
    logger.info("  3. Run 03_download_papers.py to download PDFs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
