import socket
import asyncio

async def handle_client(reader, writer):
    print("📞 Call Received on Outbound Socket!")
    
    # 1. Answer the call
    writer.write(b"connect\n\n")
    await writer.drain()
    
    # 2. Command FreeSWITCH to play a tone directly
    writer.write(b"sendmsg\ncall-command: execute\nexecute-app-name: gentones\nexecute-app-arg: %(1000,0,800)\n\n")
    await writer.drain()
    print("✅ Call Answered and Tone Played!")
    
    # Keep connection open briefly
    await asyncio.sleep(5)
    writer.write(b"sendmsg\ncall-command: hangup\n\n")
    await writer.drain()
    writer.close()

async def main():
    # Start a socket server on port 8084
    server = await asyncio.start_server(handle_client, '0.0.0.0', 8084)
    print("🎧 Outbound Socket Listening on port 8084...")
    async with server:
        await server.serve_forever()

if __name__ == "__main__":
    asyncio.run(main())
