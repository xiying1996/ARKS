#!/usr/bin/env python3
"""Quick test script to verify BGE-large embedding model integration."""

import sys
from pathlib import Path
from benchmarks.baseline_system import BaselineSystemAdapter, DEFAULT_EMBEDDING_MODEL

def test_embedding_model_parameter():
    """Test that BaselineSystemAdapter accepts embedding_model parameter."""
    
    print("=" * 70)
    print("BGE-large Integration Test")
    print("=" * 70)
    
    # Test 1: Default embedding model
    print("\n✓ Test 1: Instantiate with default embedding model")
    try:
        adapter_default = BaselineSystemAdapter()
        assert adapter_default._embedding_model == DEFAULT_EMBEDDING_MODEL
        print(f"  Default model: {DEFAULT_EMBEDDING_MODEL}")
        print(f"  ✅ PASSED")
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        return False
    
    # Test 2: Custom BGE-large embedding model
    print("\n✓ Test 2: Instantiate with BGE-large embedding model")
    try:
        bge_model = "BAAI/bge-large-en-v1.5"
        adapter_bge = BaselineSystemAdapter(embedding_model=bge_model)
        assert adapter_bge._embedding_model == bge_model
        print(f"  Custom model: {bge_model}")
        print(f"  ✅ PASSED")
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        return False
    
    # Test 3: Verify strategy parameter still works
    print("\n✓ Test 3: Instantiate with custom strategy and embedding model")
    try:
        adapter_hybrid = BaselineSystemAdapter(
            strategy="hybrid",
            embedding_model="BAAI/bge-large-en-v1.5"
        )
        assert adapter_hybrid._strategy == "hybrid"
        assert adapter_hybrid._embedding_model == "BAAI/bge-large-en-v1.5"
        print(f"  Strategy: {adapter_hybrid._strategy}")
        print(f"  Embedding model: {adapter_hybrid._embedding_model}")
        print(f"  ✅ PASSED")
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        return False
    
    # Test 4: Verify all cache parameters work together
    print("\n✓ Test 4: Instantiate with all parameters")
    try:
        adapter_full = BaselineSystemAdapter(
            cache_dir="benchmarks/cache",
            reuse_index=True,
            rebuild_index=False,
            strategy="hybrid",
            embedding_model="BAAI/bge-large-en-v1.5"
        )
        assert adapter_full._embedding_model == "BAAI/bge-large-en-v1.5"
        print(f"  Cache dir: {adapter_full._cache_dir}")
        print(f"  Strategy: {adapter_full._strategy}")
        print(f"  Embedding model: {adapter_full._embedding_model}")
        print(f"  ✅ PASSED")
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        return False
    
    print("\n" + "=" * 70)
    print("✅ All tests passed! BGE-large integration is ready.")
    print("=" * 70)
    print("\nNext step: Run SciFact benchmark with BGE-large")
    print("Command:")
    print("  python benchmarks/run_public_baseline.py scifact --full --force \\")
    print("    --embedding-model BAAI/bge-large-en-v1.5")
    print("\nOr with default MiniLM model:")
    print("  python benchmarks/run_public_baseline.py scifact --full --force")
    print()
    
    return True

if __name__ == "__main__":
    success = test_embedding_model_parameter()
    sys.exit(0 if success else 1)
