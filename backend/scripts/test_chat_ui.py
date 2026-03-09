#!/usr/bin/env python3
"""
Test script to simulate the chat interface and verify:
1. Chat response with citations
2. Rerank node timing in metadata
"""
import asyncio
import json
import sys
from pathlib import Path

import httpx

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Test credentials (ShopMax support user with e-commerce KB data)
EMAIL = "support@shopmax.com"
PASSWORD = "shopmax2024"
BASE_URL = "http://localhost:8000"


async def test_chat_interface():
    """Test the chat interface with a query about payment gateway errors."""
    
    print("\n=== Testing Chat Interface ===\n")
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        # 1. Login
        print("1. Logging in...")
        login_resp = await client.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": EMAIL, "password": PASSWORD}
        )
        if login_resp.status_code != 200:
            print(f"❌ Login failed: {login_resp.text}")
            return
        
        token = login_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        print(f"✅ Logged in successfully")
        
        # 2. Get user info to find tenant/project
        print("\n2. Getting user info...")
        me_resp = await client.get(f"{BASE_URL}/api/auth/me", headers=headers)
        user_data = me_resp.json()
        print(f"✅ User: {user_data['email']}")
        
        # 3. Get tenants
        print("\n3. Getting tenants...")
        tenants_resp = await client.get(f"{BASE_URL}/api/tenants", headers=headers)
        tenants = tenants_resp.json()
        
        if not tenants:
            print("❌ No tenants found")
            return
        
        tenant = tenants[0]
        tenant_id = tenant["id"]
        print(f"✅ Using tenant: {tenant['name']} (ID: {tenant_id})")
        
        # 4. Get projects
        print("\n4. Getting projects...")
        projects_resp = await client.get(
            f"{BASE_URL}/api/tenants/{tenant_id}/projects",
            headers=headers
        )
        projects = projects_resp.json()
        
        if not projects:
            print("❌ No projects found")
            return
        
        project = projects[0]
        project_id = project["id"]
        print(f"✅ Using project: {project['name']} (ID: {project_id})")
        
        # 5. Send chat message
        print("\n5. Sending chat query: 'What are the common payment gateway error codes?'")
        chat_payload = {
            "message": "What are the common payment gateway error codes?",
            "tenant_id": tenant_id,
            "project_id": project_id,
            "chat_history": []
        }
        
        print("\n📨 Waiting for response (streaming)...\n")
        print("-" * 80)
        
        full_answer = ""
        citations = []
        node_timings = None
        confidence = None
        
        async with client.stream(
            "POST",
            f"{BASE_URL}/api/chat",
            json=chat_payload,
            headers=headers
        ) as response:
            if response.status_code != 200:
                print(f"❌ Chat request failed: {await response.aread()}")
                return
            
            async for line in response.aiter_lines():
                if not line or not line.startswith("data: "):
                    continue
                
                data_str = line[6:]  # Remove "data: " prefix
                try:
                    data = json.loads(data_str)
                    msg_type = data.get("type")
                    payload = data.get("payload", {})
                    
                    if msg_type == "token":
                        text = payload.get("text", "")
                        full_answer += text
                        print(text, end="", flush=True)
                    
                    elif msg_type == "citation":
                        citations.append(payload)
                    
                    elif msg_type == "done":
                        confidence = payload.get("confidence")
                        node_timings = payload.get("node_timings")
                        print("\n")
                        break
                
                except json.JSONDecodeError:
                    continue
        
        print("-" * 80)
        
        # 6. Display results
        print("\n📊 RESULTS:")
        print(f"\n✅ Full Answer ({len(full_answer)} chars):")
        print(f"{full_answer[:200]}..." if len(full_answer) > 200 else full_answer)
        
        print(f"\n✅ Citations ({len(citations)} total):")
        for i, citation in enumerate(citations, 1):
            print(f"  [{i}] {citation.get('source_name', 'Unknown')} ({citation.get('source_type', 'unknown')})")
            if 'text' in citation:
                excerpt = citation['text'][:100]
                print(f"      \"{excerpt}...\"")
        
        print(f"\n✅ Confidence: {confidence}")
        
        print(f"\n✅ Node Timings:")
        if node_timings:
            for node_name, timing_ms in node_timings.items():
                print(f"  - {node_name}: {timing_ms}ms")
            
            # Check if rerank node is present
            if "rerank" in node_timings:
                print(f"\n🎯 RERANK NODE DETECTED: {node_timings['rerank']}ms")
            else:
                print("\n⚠️  Rerank node timing NOT found in response metadata")
        else:
            print("  ❌ No node timings in response")
        
        # 7. Summary
        print("\n" + "=" * 80)
        print("TEST SUMMARY:")
        print(f"  ✅ Chat response received: YES")
        print(f"  ✅ Answer length: {len(full_answer)} characters")
        print(f"  ✅ Citations returned: {len(citations)}")
        print(f"  ✅ Node timings present: {'YES' if node_timings else 'NO'}")
        print(f"  ✅ Rerank timing shown: {'YES' if node_timings and 'rerank' in node_timings else 'NO'}")
        print("=" * 80)


if __name__ == "__main__":
    asyncio.run(test_chat_interface())
