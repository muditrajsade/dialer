import boto3
from datetime import datetime, timezone

def delete_files_by_date_and_prefix(bucket_name, prefix, start_date, end_date, dry_run=True):
    s3_client = boto3.client('s3')
    paginator = s3_client.get_paginator('list_objects_v2')
    
    objects_to_delete = []
    total_deleted = 0
    
    print(f"Scanning '{bucket_name}/{prefix}' for files between {start_date.date()} and {end_date.date()}...\n")
    
    try:
        # The paginator handles both the 1000-file limit and the folder filtering
        for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
            if 'Contents' in page:
                for obj in page['Contents']:
                    # Check if the file's LastModified date falls within our range
                    if start_date <= obj['LastModified'] <= end_date:
                        objects_to_delete.append({'Key': obj['Key']})
                        
                        if dry_run:
                            print(f"[DRY RUN] Would delete: {obj['Key']} (Uploaded: {obj['LastModified']})")
                        
                        # S3 allows deleting up to 1000 objects in a single API call
                        if len(objects_to_delete) >= 1000:
                            if not dry_run:
                                response = s3_client.delete_objects(
                                    Bucket=bucket_name, 
                                    Delete={'Objects': objects_to_delete}
                                )
                                print(f"Deleted {len(response.get('Deleted', []))} files...")
                            
                            total_deleted += len(objects_to_delete)
                            objects_to_delete = [] # Reset the batch list

        # Delete any remaining files in the final batch
        if objects_to_delete:
            if not dry_run:
                response = s3_client.delete_objects(
                    Bucket=bucket_name, 
                    Delete={'Objects': objects_to_delete}
                )
                print(f"Deleted {len(response.get('Deleted', []))} files...")
            
            total_deleted += len(objects_to_delete)
            
        if dry_run:
            print(f"\n✅ DRY RUN COMPLETE. Found {total_deleted} files matching the criteria.")
            print("To actually delete them, change 'DRY_RUN = True' to 'DRY_RUN = False' in the script.")
        else:
            print(f"\n✅ DELETION COMPLETE. Successfully deleted {total_deleted} files.")

    except Exception as e:
        print(f"Error accessing S3: {e}")

# --- Configuration ---
if __name__ == "__main__":
    # Your specific bucket and folder
    TARGET_BUCKET = 'my-livekit-recordings-2026'
    TARGET_PREFIX = 'recordings/' 
    
    # SAFETY SWITCH: Set to False ONLY when you are ready to permanently delete files
    DRY_RUN = False
    
    # Updated Date Range: May 1st to May 31st
    # Note: AWS S3 uses UTC time. 
    START_DATE = datetime(2026, 5, 8, tzinfo=timezone.utc)
    
    # Set to the very last second of May 3rd to include the whole day
    END_DATE = datetime(2026, 5, 8, 23, 59, 59, tzinfo=timezone.utc)
    
    delete_files_by_date_and_prefix(TARGET_BUCKET, TARGET_PREFIX, START_DATE, END_DATE, DRY_RUN)