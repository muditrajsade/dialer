import asyncio
import os
import io
import csv
import pandas as pd
from fastapi import FastAPI, UploadFile, File, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from livekit import api
from datetime import datetime

# Load AWS credentials
load_dotenv(".env.local")

app = FastAPI(title="LiveKit Outbound Dialer - Server 1")

# ==========================================
# --- SERVER 4 SPECIFIC CONFIGURATION ---
# ==========================================
SERVER_NAME = "SERVER 4"
LOG_FILE = "call_logs_4.csv"
CALLER_ID = "+918065480174"
AGENT_NAME = "godrej agent a"

LK_URL = "wss://vcagent-6kbwve68.livekit.cloud"
LK_API_KEY = "APIFGd5RXWWmvXF"
LK_API_SECRET = "onxu0mcKc0qfm4u4imAitJopQA5OZACtgnz7O509hXC"
SIP_TRUNK_ID = "ST_hxWpq2UVnRcm"
# ==========================================
# ==========================================
# ==========================================
# ==========================================

# Initialize CSV with headers if it doesn't exist
if not os.path.exists(LOG_FILE):
    with open(LOG_FILE, mode='w', newline='') as f:
        csv.writer(f).writerow(["Phone Number", "Status", "Timestamp"])

def log_call_status(phone: str, status: str):
    with open(LOG_FILE, mode='a', newline='') as f:
        csv.writer(f).writerow([phone, status, datetime.now().strftime('%Y-%m-%d %H:%M:%S')])

async def run_dialer_logic(df: pd.DataFrame):
    # Connect using this specific server's credentials
    async with api.LiveKitAPI(LK_URL, LK_API_KEY, LK_API_SECRET) as lkapi:
        
        for index, row in df.iterrows():
            raw_number = str(row['Phone']).strip()
            phone_number = f"+91{raw_number[-10:]}" if not raw_number.startswith("+") else raw_number

            print(f"🚀 [{SERVER_NAME}] Processing: {phone_number} (Dialing from: {CALLER_ID})")

            try:
                room_name = f"outbound-{phone_number}-{datetime.now().strftime('%H%M%S')}"
                sip_identity = f"sip-user-{phone_number}"
                
                # 0. Create room
                await lkapi.room.create_room(
                    api.CreateRoomRequest(
                        name=room_name,
                        empty_timeout=30,  
                        max_participants=2 
                    )
                )

                # 1. Trigger SIP Call
                print(f"☎️ Ringing {phone_number}...")
                await lkapi.sip.create_sip_participant(
                    api.CreateSIPParticipantRequest(
                        sip_trunk_id=SIP_TRUNK_ID,
                        sip_call_to=phone_number,
                        sip_number=CALLER_ID,      
                        room_name=room_name,
                        participant_identity=sip_identity
                    )
                )

                # 2. Smart Polling
                user_answered = False
                for _ in range(15): 
                    await asyncio.sleep(2)
                    try:
                        room_participants = await lkapi.room.list_participants(api.ListParticipantsRequest(room=room_name))
                        for p in room_participants.participants:
                            if p.identity == sip_identity:
                                if p.attributes.get("sip.callStatus", "") == "active":
                                    user_answered = True
                                    break
                        if user_answered: break
                    except Exception:
                        pass 

                # 3. Handle No Answer
                if not user_answered:
                    print(f"🚫 {phone_number} did not answer. Moving to next lead.")
                    log_call_status(phone_number, "Dropped / No Answer")
                    continue 

                # 4. Handle Answer & Dispatch Agent
                print(f"📞 User picked up! Dispatching AI Agent: {AGENT_NAME}")
                
                for attempt in range(3):
                    try:
                        await lkapi.agent_dispatch.create_dispatch(
                            api.CreateAgentDispatchRequest(agent_name=AGENT_NAME, room=room_name)
                        )
                        break
                    except Exception as e:
                        if attempt == 2: raise e
                        await asyncio.sleep(1.5)
                
                now = datetime.now()
                current_egress_id = ""
                
                # Egress with Retry
                for attempt in range(3):
                    try:
                        egress_response = await lkapi.egress.start_room_composite_egress(
                            api.RoomCompositeEgressRequest(
                                room_name=room_name,
                                file=api.EncodedFileOutput(
                                    filepath=f"recordings/{room_name}_{now.strftime('%Y-%m-%d_%H-%M-%S')}.mp4",
                                    disable_manifest=True,
                                    s3=api.S3Upload(
                                        access_key=os.getenv("AWS_ACCESS_KEY_ID"),
                                        secret=os.getenv("AWS_SECRET_ACCESS_KEY"),
                                        region=os.getenv("AWS_REGION"),
                                        bucket=os.getenv("AWS_S3_BUCKET")
                                    )
                                )
                            )
                        )
                        current_egress_id = egress_response.egress_id
                        break
                    except Exception as e:
                        if attempt == 2:
                            print(f"❌ Recording failed: {e}")
                        await asyncio.sleep(2)
                
                print(f"👀 Monitoring call for {phone_number}...")
                while True:
                    await asyncio.sleep(5) 
                    try:
                        res = await lkapi.room.list_participants(api.ListParticipantsRequest(room=room_name))
                        sip_present = any(p.identity == sip_identity for p in res.participants)
                        if not sip_present:
                            print(f"👋 User {phone_number} hung up. Cleaning up room.")
                            await lkapi.room.delete_room(api.DeleteRoomRequest(room=room_name))
                            log_call_status(phone_number, "Picked Up - Completed")
                            break
                    except Exception:
                        log_call_status(phone_number, "Picked Up - Completed")
                        break

                if current_egress_id:
                    print(f"⏳ Waiting for Egress {current_egress_id} to upload to S3...")
                    while True:
                        await asyncio.sleep(3)
                        try:
                            egress_info = await lkapi.egress.list_egress(api.ListEgressRequest(egress_id=current_egress_id))
                            if not egress_info.items or egress_info.items[0].status in [3, 4]:
                                 break
                        except Exception:
                            break

            except Exception as e:
                print(f"❌ Error for {phone_number}: {e}")
                log_call_status(phone_number, f"Error: {e}")

            await asyncio.sleep(3)

@app.post("/upload-leads/")
async def upload_leads(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(status_code=400, detail="Invalid file headers. Please upload an Excel file.")
    try:
        contents = await file.read()
        df = pd.read_excel(io.BytesIO(contents))
        if 'Phone' not in df.columns:
            raise HTTPException(status_code=400, detail="Excel must have a 'Phone' column.")
        background_tasks.add_task(run_dialer_logic, df)
        return {"message": f"Successfully queued {len(df)} calls to {SERVER_NAME}."}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.get("/")
def health_check():
    return {"status": f"{SERVER_NAME} is online"}