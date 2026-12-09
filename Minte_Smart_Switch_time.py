
#  Minte Smart Switch 4ch Python Code  Timer , Alarm , Calender 
# Combined Scheduler: Timer + Alarm + Calendar for ESP12F with Device ID Support

import paho.mqtt.client as mqtt
import json
import time
from datetime import datetime, timedelta
import threading
import os
from flask import Flask, jsonify
import logging
from enum import Enum
os.makedirs('/tmp', exist_ok=True)

# Flask app for Render health checks
app = Flask(__name__)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Enum for repeat modes
class RepeatMode(Enum):
    ONCE = 'once'
    DAILY = 'daily'
    WEEKLY = 'weekly'
    MONTHLY = 'monthly'
    YEARLY = 'yearly'

class CombinedScheduler:
    def __init__(self):
        # Initialize client first
        self.client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        
        # Store all schedules with device_id
        self.timers = []      # Format: {device_id, timer_data}
        self.alarms = []      # Format: {device_id, alarm_data}
        self.events = []      # Format: {device_id, event_data}
        
        # Data files - use /tmp for Render's ephemeral filesystem
        self.timers_file = "/tmp/active_timers.json"
        self.events_file = "/tmp/calendar_events.json"
        self.alarms_file = "/tmp/active_alarms.json"
        
        # MQTT topics - Unified for ESP12F
        self.topic_switch_base = "smartSwitch/app/cmd"
        self.topic_status = "smart/status"
        
        # Timer topics
        self.topic_add_timer = "philos/timer/add"
        self.topic_cancel_timer = "philos/timer/cancel"
        self.topic_list_timers = "philos/timer/list"
        self.topic_stop_timer = "philos/timer/stop"        # For STOP command
        self.topic_restart_timer = "philos/timer/restart"  # For RESTART command
        self.topic_edit_timer = "philos/timer/edit"
        self.topic_pause_timer = "philos/timer/pause"
        self.topic_resume_timer = "philos/timer/resume"
        self.topic_request_timers = "smart/timer/request"  # or "philos/timer/request"
        self.topic_send_timers = "smart/timer/send"  # or "philos/timer/send"
        self.topic_timer_status_request = "smart/timer/status_request"
        self.topic_timer_status_update = "smart/timer/status_update"
        
        
        # Alarm topics
        self.topic_add_alarm = "smart/alarm/add"
        self.topic_delete_alarm = "smart/alarm/delete"
        self.topic_list_alarms = "smart/alarm/list"
        self.topic_control_alarm = "smart/alarm/control"
        self.topic_request_alarms = "smart/alarm/request"
        self.topic_send_alarms = "smart/alarm/send"
        
        # Calendar topics
        self.topic_add_event = "philos/calendar/add"
        self.topic_delete_event = "philos/calendar/delete"
        self.topic_list_events = "philos/calendar/list"
        self.topic_control_event = "philos/calendar/control"
        self.topic_request_events = "philos/calendar/request"
        
        # Load existing data
        self.load_timers()
        self.load_alarms()
        self.load_events()
        
        logger.info("🤖 Combined Scheduler: Timer + Alarm + Calendar Initialized")
        logger.info(f"📊 Loaded {len(self.timers)} timers, {len(self.alarms)} alarms, {len(self.events)} events")
    
    # ========== HELPER FUNCTIONS ==========
    def datetime_to_str(self, dt):
        """Convert datetime to ISO string"""
        return dt.isoformat() if dt else None
    
    def str_to_datetime(self, s):
        """Convert ISO string to datetime"""
        return datetime.fromisoformat(s) if s else None
    
    # ========== TIMER FUNCTIONS ==========
    def load_timers(self):
        try:
            if os.path.exists(self.timers_file):
                with open(self.timers_file, 'r') as f:
                    saved_timers = json.load(f)
                    for timer in saved_timers:
                        timer['end_time'] = self.str_to_datetime(timer['end_time'])
                        timer['created_at'] = self.str_to_datetime(timer['created_at'])
                    
                        # Add missing fields for backward compatibility
                        if 'isRunning' not in timer:
                            timer['isRunning'] = timer.get('active', True)
                        if 'paused_remaining' not in timer:
                            timer['paused_remaining'] = None
                    
                        # Parse hours, minutes, seconds from duration if missing
                        if 'hours' not in timer and 'duration' in timer:
                            duration_parts = timer['duration'].split(':')
                            timer['hours'] = int(duration_parts[0])
                            timer['minutes'] = int(duration_parts[1])
                            timer['seconds'] = int(duration_parts[2])
                        
                    self.timers = saved_timers
                logger.info(f"✅ Loaded {len(self.timers)} timers")
        except Exception as e:
            logger.error(f"❌ Error loading timers: {e}")
            self.timers = []
    
    def save_timers(self):
        try:
            timers_to_save = []
            for timer in self.timers:
                timer_copy = timer.copy()
                # Convert datetime objects to strings
                timer_copy['end_time'] = self.datetime_to_str(timer['end_time'])

                timer_copy['created_at'] = self.datetime_to_str(timer['created_at'])
                timers_to_save.append(timer_copy)
            with open(self.timers_file, 'w') as f:
                json.dump(timers_to_save, f, indent=2)
        except Exception as e:
            logger.error(f"❌ Error saving timers: {e}")
            
            
    def add_timer(self, payload):
        try:
            timer_data = json.loads(payload)
        
            required = ['device_id', 'id', 'hours', 'minutes', 'seconds', 'switch', 'action']
            if not all(field in timer_data for field in required):
                logger.error("❌ Invalid timer data - missing device_id or other fields")
                return
        
            # Check if this is a sync-only message (from send_all_timers)
            is_sync_only = timer_data.get('sync_only', False)
        
            duration = timedelta(
                hours=timer_data['hours'],
                minutes=timer_data['minutes'],
                seconds=timer_data['seconds']
            )
            end_time = datetime.now() + duration
        
            timer = {
                'device_id': timer_data['device_id'], 
                'id': timer_data['id'],
                'duration': f"{timer_data['hours']:02d}:{timer_data['minutes']:02d}:{timer_data['seconds']:02d}",
                'end_time': end_time,
                'switch': timer_data['switch'],
                'action': timer_data['action'],
                'label': timer_data.get('label', 'Timer'),
                'created_at': datetime.now(),
                'active': timer_data.get('active', True),
                'isRunning': timer_data.get('isRunning', True),
                'paused_remaining': timer_data.get('paused_remaining', None),
                'sync_only': is_sync_only  # Store this flag
            }
        
            # Check if timer already exists
            existing_timer = None
            for t in self.timers:
                if t['id'] == timer['id'] and t['device_id'] == timer['device_id']:
                    existing_timer = t
                    break
        
            if existing_timer:
                # Update existing timer
                existing_timer.update(timer)
                logger.info(f"🔄 Timer {timer['id']} updated for device {timer['device_id']}")
                if not is_sync_only:
                    self.client.publish(self.topic_status, f"TIMER_UPDATED:{timer['id']}")
            else:
                # Add new timer
                self.timers.append(timer)
                logger.info(f"⏱️ Timer {'synced' if is_sync_only else 'added'} for device {timer['device_id']}: {timer['label']}")
                if not is_sync_only:
                    self.client.publish(self.topic_status, f"TIMER_ADDED:{timer['id']}")
        
            self.save_timers()

            # Only log and calculate remaining if it's a real timer (not sync)
            if not is_sync_only and timer['active'] and timer['isRunning']:
                remaining = end_time - datetime.now()
                hours, remainder = divmod(int(remaining.total_seconds()), 3600)
                minutes, seconds = divmod(remainder, 60)
            
                if timer['switch'] == 0:
                    logger.info(f"   ALL Switches -> {timer['action']} in {hours:02d}:{minutes:02d}:{seconds:02d}")
                else:
                    logger.info(f"   Switch {timer['switch']} -> {timer['action']} in {hours:02d}:{minutes:02d}:{seconds:02d}")
        
        except Exception as e:
            logger.error(f"💥 Error adding timer: {e}")
            
    def cancel_timer(self, payload):
        """Permanently delete a timer"""
        try:
            # Format: "device_id:timer_id"
            parts = payload.split(':')
            if len(parts) != 2:
                logger.error("❌ Invalid cancel format")
                return
        
            device_id, timer_id = parts
            initial_count = len(self.timers)
            logger.info(f"🗑️ DELETE request for timer {timer_id} from device {device_id}")
        
            # REMOVE the timer completely
            self.timers = [t for t in self.timers if not (t['id'] == timer_id and t['device_id'] == device_id)]
        
            if len(self.timers) < initial_count:
                self.save_timers()
                logger.info(f"✅ Timer {timer_id} PERMANENTLY DELETED from Python. Remaining timers: {len(self.timers)}")
                self.client.publish(self.topic_status, f"TIMER_DELETED:{timer_id}")
            else:
                logger.warning(f"⚠️ Timer {timer_id} not found for device {device_id}")
            
        except Exception as e:
            logger.error(f"💥 Error deleting timer: {e}")
            
            
    def stop_timer(self, payload):
        """Stop timer when switch is turned OFF (mark inactive, don't remove)"""
        try:
            parts = payload.split(':')
            if len(parts) != 2:
                logger.error("❌ Invalid stop format")
                return
        
            device_id, timer_id = parts
            logger.info(f"🛑 STOP timer {timer_id} for device {device_id}")
        
            # Find and stop the timer (mark inactive, don't remove)
            for timer in self.timers:
                if timer['id'] == timer_id and timer['device_id'] == device_id:
                    timer['active'] = False
                    timer['isRunning'] = False
                    self.save_timers()
                    logger.info(f"   Timer {timer_id} stopped (kept in list)")
                    self.client.publish(self.topic_status, f"TIMER_STOPPED:{timer_id}")
                    return
        
            logger.warning(f"⚠️ Timer {timer_id} not found for device {device_id}")
        
        except Exception as e:
            logger.error(f"💥 Error stopping timer: {e}")
            
    
    
    def restart_timer(self, payload):
        """Restart timer when switch is turned ON (reactivate)"""
        try:
            parts = payload.split(':')
            if len(parts) != 2:
                logger.error("❌ Invalid restart format")
                return
        
            device_id, timer_id = parts
            logger.info(f"🔄 RESTART timer {timer_id} for device {device_id}")
        
            # Find and restart the timer
            for timer in self.timers:
                if timer['id'] == timer_id and timer['device_id'] == device_id:
                    # Parse original duration
                    duration_parts = timer['duration'].split(':')
                    hours = int(duration_parts[0])
                    minutes = int(duration_parts[1])
                    seconds = int(duration_parts[2])
                
                    # Calculate new end time
                    duration = timedelta(hours=hours, minutes=minutes, seconds=seconds)
                    new_end_time = datetime.now() + duration
                
                    # Update timer (reactivate) - IMPORTANT: Remove sync_only flag
                    timer['end_time'] = new_end_time
                    timer['active'] = True
                    timer['isRunning'] = True
                    timer['sync_only'] = False  # Remove sync_only flag so it can trigger ESP
                    if 'paused_remaining' in timer:
                        timer.pop('paused_remaining', None)
                
                    self.save_timers()
                
                    remaining = new_end_time - datetime.now()
                    hours_left, remainder = divmod(int(remaining.total_seconds()), 3600)
                    minutes_left, seconds_left = divmod(remainder, 60)
                
                    logger.info(f"   Timer {timer_id} restarted, ends in {hours_left:02d}:{minutes_left:02d}:{seconds_left:02d}")
                    self.client.publish(self.topic_status, f"TIMER_RESTARTED:{timer_id}")
                    return
        
            logger.warning(f"⚠️ Timer {timer_id} not found for device {device_id}")
        
        except Exception as e:
            logger.error(f"💥 Error restarting timer: {e}")
        
    
    def check_timers(self):
        now = datetime.now()
        timers_to_update = []
    
        for timer in self.timers:
            # Only check active AND running timers
            if timer['active'] and timer['isRunning'] and now >= timer['end_time']:
                logger.info(f"🎯 TIMER COMPLETED for device {timer['device_id']}: {timer['label']}")
            
                # Only trigger ESP for non-sync timers
                if not timer.get('sync_only', False):
                    # Handle All channels or specific channel
                    if timer['switch'] == 0:
                        for channel in [1, 2, 3, 4]:
                            switch_topic = f"{self.topic_switch_base}{channel}"
                            command_with_id = f"ID:{timer['device_id']}:{timer['action']}"
                            self.client.publish(switch_topic, command_with_id)
                            logger.info(f"   ➡️ Sent to Switch {channel}: {timer['action']}")
                    else:
                        switch_topic = f"{self.topic_switch_base}{timer['switch']}"
                        command_with_id = f"ID:{timer['device_id']}:{timer['action']}"
                        self.client.publish(switch_topic, command_with_id)
                        logger.info(f"   ➡️ Sent to Switch {timer['switch']}: {timer['action']}")
            
                self.client.publish(self.topic_status, f"TIMER_COMPLETED:{timer['id']}")
            
                # Mark as inactive
                timer['active'] = False
                timer['isRunning'] = False
                timer.pop('paused_remaining', None)
                timers_to_update.append(timer)
    
        if timers_to_update:
            self.save_timers()
    
    
    def pause_timer(self, payload):
        """Pause timer when pause icon is clicked"""
        try:
            # Expected format: "device_id:timer_id"
            parts = payload.split(':')
            if len(parts) != 2:
                logger.error("❌ Invalid pause format")
                return
        
            device_id, timer_id = parts
            logger.info(f"⏸️ PAUSE timer {timer_id} for device {device_id}")
        
            # Find and pause the timer
            for timer in self.timers:
                if timer['id'] == timer_id and timer['device_id'] == device_id:
                    if timer['active'] and timer['isRunning']:
                        # Calculate remaining seconds at pause moment
                        now = datetime.now()
                        remaining = (timer['end_time'] - now).total_seconds()
                    
                        # Store remaining time in timer (add new field if needed)
                        timer['paused_remaining'] = max(0, int(remaining))
                        timer['isRunning'] = False
                        # Keep active = True (paused but not stopped)
                    
                        self.save_timers()
                    
                        minutes_left = timer['paused_remaining'] // 60
                        seconds_left = timer['paused_remaining'] % 60
                        logger.info(f"   Timer {timer_id} paused at {minutes_left}:{seconds_left:02d} remaining")
                        self.client.publish(self.topic_status, f"TIMER_PAUSED:{timer_id}")
                    else:
                        logger.warning(f"⚠️ Timer {timer_id} is not running")
                    return
        
            logger.warning(f"⚠️ Timer {timer_id} not found for device {device_id}")
        
        except Exception as e:
            logger.error(f"💥 Error pausing timer: {e}")

    def resume_timer(self, payload):
        """Resume timer when resume icon is clicked"""
        try:
            # Expected format: "device_id:timer_id"
            parts = payload.split(':')
            if len(parts) != 2:
                logger.error("❌ Invalid resume format")
                return
        
            device_id, timer_id = parts
            logger.info(f"▶️ RESUME timer {timer_id} for device {device_id}")
        
            # Find and resume the timer
            for timer in self.timers:
                if timer['id'] == timer_id and timer['device_id'] == device_id:
                    if timer['active'] and not timer['isRunning'] and 'paused_remaining' in timer:
                        # Calculate new end time based on paused remaining
                        remaining = timer['paused_remaining']
                        new_end_time = datetime.now() + timedelta(seconds=remaining)
                    
                     # Update timer
                        timer['end_time'] = new_end_time
                        timer['isRunning'] = True
                        # Remove paused_remaining or keep it
                        # timer.pop('paused_remaining', None)
                    
                        self.save_timers()
                    
                        minutes_left = remaining // 60
                        seconds_left = remaining % 60
                        logger.info(f"   Timer {timer_id} resumed with {minutes_left}:{seconds_left:02d} remaining")
                        self.client.publish(self.topic_status, f"TIMER_RESUMED:{timer_id}")
                    else:
                        logger.warning(f"⚠️ Timer {timer_id} is not paused or no paused data")
                    return
        
            logger.warning(f"⚠️ Timer {timer_id} not found for device {device_id}")
        
        except Exception as e:
            logger.error(f"💥 Error resuming timer: {e}")
    
    
    def edit_timer(self, payload):
        """Edit/Update an existing timer with the same ID"""
        try:
            timer_data = json.loads(payload)
        
            required = ['device_id', 'id', 'hours', 'minutes', 'seconds', 'switch', 'action']
            if not all(field in timer_data for field in required):
                logger.error("❌ Invalid edit timer data - missing fields")
                return
        
            device_id = timer_data['device_id']
            timer_id = timer_data['id']
        
            logger.info(f"✏️ EDIT timer {timer_id} for device {device_id}")
        
            # Find the existing timer (even if inactive/completed)
            timer_index = None
            for i, timer in enumerate(self.timers):
                if timer['id'] == timer_id and timer['device_id'] == device_id:
                    timer_index = i
                    break
        
            if timer_index is not None:
                # Calculate new duration and end time
                duration = timedelta(
                    hours=timer_data['hours'],
                    minutes=timer_data['minutes'],
                    seconds=timer_data['seconds']
                )
                end_time = datetime.now() + duration
            
                # Update the existing timer
                self.timers[timer_index].update({
                    'hours': timer_data['hours'],
                    'minutes': timer_data['minutes'],
                    'seconds': timer_data['seconds'],
                    'duration': f"{timer_data['hours']:02d}:{timer_data['minutes']:02d}:{timer_data['seconds']:02d}",
                    'end_time': end_time,
                    'switch': timer_data['switch'],
                    'action': timer_data['action'],
                    'label': timer_data.get('label', 'Timer'),
                    'active': True,  # Reactivate if it was completed
                    'isRunning': True
                })
            
                self.save_timers()
            
                remaining = end_time - datetime.now()
                hours, remainder = divmod(int(remaining.total_seconds()), 3600)
                minutes, seconds = divmod(remainder, 60)
            
                logger.info(f"✅ Timer {timer_id} updated successfully")
                self.client.publish(self.topic_status, f"TIMER_UPDATED:{timer_id}")
            else:
                logger.warning(f"⚠️ Timer {timer_id} not found, creating as new")
                self.add_timer(payload)
            
        except Exception as e:
            logger.error(f"💥 Error editing timer: {e}")
            

    def send_timer_status(self, payload):
        """Send current status of all running timers for a device"""
        try:
            device_id = payload.strip()
            logger.info(f"⏱️ Timer status request received for device: {device_id}")
        
            # Get running timers for this device
            running_timers = []
            for timer in self.timers:
                if timer['device_id'] == device_id and timer['active'] and timer['isRunning']:
                    # Calculate remaining seconds
                    now = datetime.now()
                    remaining = (timer['end_time'] - now).total_seconds()
                
                    timer_status = {
                        'device_id': timer['device_id'],
                        'id': timer['id'],
                        'remaining': max(0, int(remaining)),
                        'isRunning': timer['isRunning'],
                        'active': timer['active'],
                        'timestamp': now.isoformat()
                    }
                    running_timers.append(timer_status)
                    logger.info(f"   📊 Timer {timer['id']} has {max(0, int(remaining))}s remaining")
        
            # Send status for each running timer
            for status in running_timers:
                status_json = json.dumps(status)
                self.client.publish('smart/timer/status_update', status_json)
                logger.info(f"   📤 Sent timer {status['id']} status: {status['remaining']}s remaining")
        
            if not running_timers:
                logger.info(f"   No running timers for device {device_id}")
        
            logger.info(f"✅ Sent status for {len(running_timers)} running timers to device {device_id}")
        
        except Exception as e:
            logger.error(f"💥 Error sending timer status: {e}")
    
    
    def send_all_timers(self, payload):
        """Send all timers for a specific device with their CURRENT state"""
        try:
            device_id = payload.strip()
            logger.info(f"📤 Timer request received for device: {device_id}")
        
            # Get ALL timers for this device
            device_timers = [timer for timer in self.timers if timer['device_id'] == device_id]
        
            # Send each timer to the App with its CURRENT state
            for timer in device_timers:
                # Create a copy for sending
                timer_copy = timer.copy()
            
                # Calculate CURRENT remaining seconds if timer is active and running
                now = datetime.now()
                if timer['active'] and timer['isRunning']:
                    # Calculate actual remaining time based on original end_time
                    remaining = (timer['end_time'] - now).total_seconds()
                    timer_copy['remainingSeconds'] = max(0, int(remaining))
                
                    # Update end_time to reflect current state (but don't modify original)
                    timer_copy['end_time'] = self.datetime_to_str(now + timedelta(seconds=max(0, int(remaining))))
                    logger.info(f"   Timer {timer['id']} has {max(0, int(remaining))}s remaining")
                elif timer.get('paused_remaining'):
                    # For paused timers, send the paused remaining time
                    timer_copy['remainingSeconds'] = timer['paused_remaining']
                    timer_copy['end_time'] = self.datetime_to_str(now + timedelta(seconds=timer['paused_remaining']))
                    timer_copy['isRunning'] = False
                    logger.info(f"   Timer {timer['id']} is paused with {timer['paused_remaining']}s remaining")
                else:
                    # For inactive/completed timers
                    timer_copy['remainingSeconds'] = 0
                    timer_copy['end_time'] = self.datetime_to_str(timer['end_time'])
                    logger.info(f"   Timer {timer['id']} is inactive")
            
                # Convert datetime objects to strings
                timer_copy['created_at'] = self.datetime_to_str(timer['created_at'])
            
                # Mark as sync_only so it doesn't trigger ESP
                timer_copy['sync_only'] = True
            
                # Remove any fields that might cause issues
                timer_copy.pop('paused_remaining', None)
            
                timer_json = json.dumps(timer_copy)
                self.client.publish(self.topic_add_timer, timer_json)
                logger.info(f"   📤 Sent timer {timer['id']} to device (current state)")
        
            logger.info(f"✅ Sent {len(device_timers)} timers to device {device_id}")
            self.client.publish(self.topic_status, f"TIMER_SYNC_COMPLETE:{device_id}:{len(device_timers)}")
        
        except Exception as e:
            logger.error(f"💥 Error sending timers: {e}")
        
    
    # ========== ALARM FUNCTIONS ==========
    def load_alarms(self):
        try:
            if os.path.exists(self.alarms_file):
                with open(self.alarms_file, 'r') as f:
                    self.alarms = json.load(f)
                logger.info(f"✅ Loaded {len(self.alarms)} alarms")
        except Exception as e:
            logger.error(f"❌ Error loading alarms: {e}")
            self.alarms = []
            
            
    def save_timers(self):
        try:
            timers_to_save = []
            for timer in self.timers:
                timer_copy = timer.copy()
                # Convert datetime objects to strings
                timer_copy['end_time'] = self.datetime_to_str(timer['end_time'])
                timer_copy['created_at'] = self.datetime_to_str(timer['created_at'])
                timers_to_save.append(timer_copy)
            with open(self.timers_file, 'w') as f:
                json.dump(timers_to_save, f, indent=2)
        except Exception as e:
            logger.error(f"❌ Error saving timers: {e}")
            

    def control_alarm(self, payload):
        try:
            control_data = json.loads(payload)
            logger.info(f"🔧 ALARM CONTROL RECEIVED: {control_data}")
        
            required = ['device_id', 'id', 'enabled']
            if not all(field in control_data for field in required):
                logger.error("❌ Invalid alarm control data - missing fields")
                return
        
            device_id = control_data['device_id']
            alarm_id = control_data['id']
            enabled = control_data['enabled']
        
            # Find and update alarm
            alarm_found = False
            for alarm in self.alarms:
                if alarm['id'] == alarm_id and alarm['device_id'] == device_id:
                    old_status = alarm['enabled']
                    alarm['enabled'] = enabled
                    self.save_alarms()
                
                    action = "resumed" if enabled else "paused"
                    logger.info(f"⚙️ Alarm {alarm_id} {action} for device {device_id}")
                    self.client.publish(self.topic_status, f"ALARM_{action.upper()}:{alarm_id}")
                    alarm_found = True
                    break
        
            if not alarm_found:
                logger.warning(f"⚠️ Alarm {alarm_id} not found for device {device_id}")
            
        except Exception as e:
            logger.error(f"💥 Error controlling alarm: {e}")

     # ========== CALENDAR FUNCTIONS ==========
    def load_events(self):
        try:
            if os.path.exists(self.events_file):
                with open(self.events_file, 'r') as f:
                    self.events = json.load(f)
                print(f"✅ Loaded {len(self.events)} calendar events")
        except Exception as e:
            print(f"❌ Error loading events: {e}")
            self.events = []
    
    def save_events(self):
        try:
            with open(self.events_file, 'w') as f:
                json.dump(self.events, f, indent=2)
        except Exception as e:
            print(f"❌ Error saving events: {e}")

    def add_event(self, payload):
        try:
            event_data = json.loads(payload)
            required = ['device_id', 'id', 'date', 'time', 'switch', 'action', 'repeatMode']
            if not all(field in event_data for field in required):
                logger.error("❌ Invalid event data - missing device_id")
                return
        
            # Check if event already exists
            existing_index = None
            for i, event in enumerate(self.events):
                if event['id'] == event_data['id'] and event['device_id'] == event_data['device_id']:
                    existing_index = i
                    break
        
            event_datetime_str = f"{event_data['date']} {event_data['time']}"
            event_datetime = datetime.strptime(event_datetime_str, "%Y-%m-%d %H:%M")
            
            if existing_index is not None:
                # UPDATE existing event - include ALL fields
                self.events[existing_index].update({
                    'datetime': event_datetime_str,
                    'year': event_datetime.year,        # ADD THIS
                    'month': event_datetime.month,      # ADD THIS
                    'day': event_datetime.day,          # ADD THIS 
                    'hour': event_datetime.hour,        # ADD THIS
                    'minute': event_datetime.minute,    # ADD THIS
                    'switch': event_data['switch'],
                    'action': event_data['action'], 
                    'repeatMode': event_data['repeatMode'],
                    'label': event_data.get('label', 'Calendar Event'),
                    'enabled': event_data.get('enabled', True),
                    'lastExecuted': None
                })
                logger.info(f"🔄 Event {event_data['id']} updated for device {event_data['device_id']}")
                self.client.publish(self.topic_status, f"CALENDAR_UPDATED:{event_data['id']}")
            else:
                # ADD new event
                event = {
                    'device_id': event_data['device_id'],
                    'id': event_data['id'],
                    'datetime': event_datetime_str,
                    'year': event_datetime.year,
                    'month': event_datetime.month,
                    'day': event_datetime.day,
                    'hour': event_datetime.hour,
                    'minute': event_datetime.minute,
                    'switch': event_data['switch'],
                    'action': event_data['action'],
                    'label': event_data.get('label', 'Calendar Event'),
                    'repeatMode': event_data['repeatMode'],
                    'lastExecuted': None,
                    'enabled': event_data.get('enabled', True)
                }
                self.events.append(event)
                logger.info(f"📅 Event {event_data['id']} added for device {event_data['device_id']}")
                self.client.publish(self.topic_status, f"CALENDAR_ADDED:{event_data['id']}")
        
            self.save_events()
        
            # Log details
            if event_data['switch'] == 0:
                logger.info(f"   ALL Switches: {event_data['date']} {event_data['time']} - {event_data['action']}")
            else:
                logger.info(f"   Switch {event_data['switch']}: {event_data['date']} {event_data['time']} - {event_data['action']}")
            logger.info(f"   Repeat: {event_data['repeatMode']}")
            logger.info(f"   Label: {event_data.get('label', 'Calendar Event')}")
            logger.info(f"   Enabled: {event_data.get('enabled', True)}")
        
        except Exception as e:
            logger.error(f"💥 Error adding/updating event: {e}")

# Update delete_event method to use device_id:
    def delete_event(self, payload):
        try:
            # Format: "device_id:event_id"
            parts = payload.split(':')
            if len(parts) != 2:
                logger.error("❌ Invalid delete format")
                return
        
            device_id, event_id = parts
            initial_count = len(self.events)
            self.events = [e for e in self.events if not (e['id'] == event_id and e['device_id'] == device_id)]
        
            if len(self.events) < initial_count:
                self.save_events()
                logger.info(f"🗑 Event {event_id} deleted for device {device_id}")
                self.client.publish(self.topic_status, f"CALENDAR_DELETED:{event_id}")
            else:
                logger.warning(f"⚠️ Event {event_id} not found for device {device_id}")
            
        except Exception as e:
            logger.error(f"💥 Error deleting event: {e}")

    
    def add_alarm(self, payload):
        try:
            alarm_data = json.loads(payload)
            required = ['device_id', 'id', 'channel', 'hour', 'minute', 'action', 'days']
            if not all(field in alarm_data for field in required):
                logger.error("❌ Invalid alarm data - missing required fields")
                return
            # Check if alarm already exists
            existing_index = None
            for i, alarm in enumerate(self.alarms):
                if alarm['id'] == alarm_data['id'] and alarm['device_id'] == alarm_data['device_id']:
                    existing_index = i
                    break

            if existing_index is not None:
                # UPDATE existing alarm - ADD label
                self.alarms[existing_index].update({
                    'channel': alarm_data['channel'],
                    'hour': alarm_data['hour'],
                    'minute': alarm_data['minute'],
                    'action': alarm_data['action'],
                    'days': alarm_data['days'],
                    'enabled': alarm_data.get('enabled', True),
                    'label': alarm_data.get('label', ''),           # ✅ ADD THIS
                    'last_triggered': None
                })
                logger.info(f"🔄 Alarm {alarm_data['id']} updated for device {alarm_data['device_id']}")
                self.client.publish(self.topic_status, f"ALARM_UPDATED:{alarm_data['id']}")
            else:
                # ADD new alarm - ADD label
                alarm = {
                    'device_id': alarm_data['device_id'],
                    'id': alarm_data['id'],
                    'channel': alarm_data['channel'],
                    'hour': alarm_data['hour'],
                    'minute': alarm_data['minute'],
                    'action': alarm_data['action'],
                    'days': alarm_data['days'],
                    'enabled': alarm_data.get('enabled', True),
                    'label': alarm_data.get('label', ''),           
                    'last_triggered': None
                }
                self.alarms.append(alarm)
                logger.info(f"⏰ Alarm {alarm_data['id']} added for device {alarm_data['device_id']}")
                self.client.publish(self.topic_status, f"ALARM_ADDED:{alarm_data['id']}")

            self.save_alarms()

            # Log details with label
            if alarm_data['channel'] == 0:
                logger.info(f"   ALL Switches: {alarm_data['hour']:02d}:{alarm_data['minute']:02d} - {alarm_data['action']}")
            else:
                logger.info(f"   Switch {alarm_data['channel']}: {alarm_data['hour']:02d}:{alarm_data['minute']:02d} - {alarm_data['action']}")
            logger.info(f"   Days: {alarm_data['days']}")
            logger.info(f"   Label: {alarm_data.get('label', '')}")  # ✅ ADD THIS
            logger.info(f"   Enabled: {alarm_data.get('enabled', True)}")

        except Exception as e:
            logger.error(f"💥 Error adding/updating alarm: {e}")

    def delete_alarm(self, payload):
        try:
            # Payload format: "device_id:alarm_id"
            parts = payload.split(':')
            if len(parts) != 2:
                logger.error("❌ Invalid delete format")
                return
        
            device_id, alarm_id = parts
            alarm_id = int(alarm_id)
        
            # Remove the alarm
            initial_count = len(self.alarms)
            self.alarms = [a for a in self.alarms if not (a['id'] == alarm_id and a['device_id'] == device_id)]
        
            if len(self.alarms) < initial_count:
                self.save_alarms()
                logger.info(f"🗑 Alarm {alarm_id} deleted for device {device_id}")
                self.client.publish(self.topic_status, f"ALARM_DELETED:{alarm_id}")
            else:
                logger.warning(f"⚠️ Alarm {alarm_id} not found for device {device_id}")
            
        except Exception as e:
            logger.error(f"💥 Error deleting alarm: {e}")
    
    
    # NEW: UPDATED to handle All channels (channel = 0)
    def check_alarms(self):
        now = datetime.now()
        current_hour = now.hour
        current_minute = now.minute
        current_day = now.weekday()  # Monday=0, Sunday=6
        current_date_str = now.strftime("%Y-%m-%d")
        
        for alarm in self.alarms:
            if not alarm['enabled']:
                continue
            
            # Check if already triggered today
            last_triggered = alarm.get('last_triggered')
            if last_triggered == current_date_str:
                continue
                
            # Check time
            if alarm['hour'] != current_hour or alarm['minute'] != current_minute:
                continue
                
            # Check day (convert to 0-based indexing)
            alarm_days = [day - 1 for day in alarm['days']]  # Convert from 1-7 to 0-6
            if current_day not in alarm_days:
                continue
            
            # Trigger alarm
            logger.info(f"🚨 ALARM TRIGGERED for device {alarm['device_id']}")
            
            # NEW: Handle All channels (channel = 0) or specific channel
            if alarm['channel'] == 0:
                # Send to ALL channels (1-4)
                for channel in [1, 2, 3, 4]:
                    switch_topic = f"{self.topic_switch_base}{channel}"

                    command_with_id = f"ID:{alarm['device_id']}:{alarm['action']}"
                    self.client.publish(switch_topic, command_with_id)
                    logger.info(f"   ➡️ Sent to Switch {channel}: {alarm['action']}")
            else:
                # Send to specific channel
                switch_topic = f"{self.topic_switch_base}{alarm['channel']}"
                command_with_id = f"ID:{alarm['device_id']}:{alarm['action']}"
                self.client.publish(switch_topic, command_with_id)
                logger.info(f"   ➡️ Sent to Switch {alarm['channel']}: {alarm['action']}")
            
            self.client.publish(self.topic_status, f"ALARM_TRIGGERED:{alarm['channel']}")
            
            # Mark as triggered today
            alarm['last_triggered'] = current_date_str
            self.save_alarms()

    
    def send_all_alarms(self, payload):
        try:
            device_id = payload.strip()
            logger.info(f"📤 Alarm request received for device: {device_id}")
        
            device_alarms = [alarm for alarm in self.alarms if alarm['device_id'] == device_id]
        
            for alarm in device_alarms:
                alarm_json = json.dumps(alarm)  # ✅ This sends ALL fields including label
                self.client.publish(self.topic_add_alarm, alarm_json)
                logger.info(f"   📤 Sent alarm {alarm['id']} to device")
        
            logger.info(f"✅ Sent {len(device_alarms)} alarms to device {device_id}")
            self.client.publish(self.topic_status, f"ALARM_SYNC_COMPLETE:{device_id}:{len(device_alarms)}")
        
        except Exception as e:
            logger.error(f"💥 Error sending alarms: {e}")
    
    def should_execute_event(self, event, now):
        if not event['enabled']:
            return False
        
        # Parse event time
        event_hour = event['hour']
        event_minute = event['minute']
        
        # Check if time matches
        if now.hour != event_hour or now.minute != event_minute:
            return False
        
        # Check if already executed this minute
        current_time_str = now.strftime("%Y-%m-%d %H:%M")
        if event.get('lastExecuted') == current_time_str:
            return False
        
        repeat_mode = event['repeatMode']
        
        if repeat_mode == 'once':
            # Check if it's the exact date
            event_date = datetime(event['year'], event['month'], event['day'])
            return event_date.date() == now.date()
            
        elif repeat_mode == 'daily':
            return True
            
        elif repeat_mode == 'weekly':
            event_date = datetime(event['year'], event['month'], event['day'])
            return event_date.weekday() == now.weekday()
            
        elif repeat_mode == 'monthly':
            return event['day'] == now.day
            
        elif repeat_mode == 'yearly':
            return event['month'] == now.month and event['day'] == now.day
            
        return False
    
    # NEW: UPDATED to handle All channels (switch = 0)
    def check_events(self):
        now = datetime.now()
        
        for event in self.events:
            if self.should_execute_event(event, now):
                logger.info(f"🎯 CALENDAR EVENT for device {event['device_id']}: {event['label']}")
                
                # NEW: Handle All channels (switch = 0) or specific channel
                if event['switch'] == 0:
                    # Send to ALL channels (1-4)
                    for channel in [1, 2, 3, 4]:
                        switch_topic = f"{self.topic_switch_base}{channel}"
                        command_with_id = f"ID:{event['device_id']}:{event['action']}"
                        self.client.publish(switch_topic, command_with_id)
                        logger.info(f"   ➡️ Sent to Switch {channel}: {event['action']}")
                else:
                    # Send to specific channel
                    switch_topic = f"{self.topic_switch_base}{event['switch']}"

                    command_with_id = f"ID:{event['device_id']}:{event['action']}"
                    self.client.publish(switch_topic, command_with_id)
                    logger.info(f"   ➡️ Sent to Switch {event['switch']}: {event['action']}")
                
                self.client.publish(self.topic_status, f"CALENDAR_TRIGGERED:{event['id']}")
                
                # Update last executed
                event['lastExecuted'] = now.strftime("%Y-%m-%d %H:%M")
                self.save_events()


    def control_event(self, payload):
        try:
            control_data = json.loads(payload)
            logger.info(f"🔧 CALENDAR CONTROL RECEIVED: {control_data}")
            required = ['device_id', 'id', 'enabled']
            if not all(field in control_data for field in required):
                logger.error("❌ Invalid calendar control data")
                return
        
            device_id = control_data['device_id']
            event_id = control_data['id']
            enabled = control_data['enabled']
        
            # Find and update event
            event_found = False
            for event in self.events:
                if event['id'] == event_id and event['device_id'] == device_id:
                    old_status = event['enabled']
                    event['enabled'] = enabled
                    self.save_events()
                
                    action = "resumed" if enabled else "paused"
                    logger.info(f"⚙️ Event {event_id} {action} for device {device_id}")
                    self.client.publish(self.topic_status, f"CALENDAR_{action.upper()}:{event_id}")
                    event_found = True
                    break
        
            if not event_found:
                logger.warning(f"⚠️ Event {event_id} not found for device {device_id}")
            
        except Exception as e:
            logger.error(f"💥 Error controlling event: {e}")

    def send_all_events(self, payload):
        try:
            device_id = payload.strip()
            logger.info(f"📤 Calendar request received for device: {device_id}")
        
            device_events = [event for event in self.events if event['device_id'] == device_id]
        
            for event in device_events:
                event_json = json.dumps(event)
                self.client.publish(self.topic_add_event, event_json)
                logger.info(f"   📤 Sent event {event['id']} to device")
        
            logger.info(f"✅ Sent {len(device_events)} events to device {device_id}")
            self.client.publish(self.topic_status, f"CALENDAR_SYNC_COMPLETE:{device_id}:{len(device_events)}")
        
        except Exception as e:
            logger.error(f"💥 Error sending events: {e}")

    
    # ========== MQTT HANDLERS ==========
    def on_connect(self, client, userdata, flags, rc, properties=None):
        if rc == 0:
            logger.info("✅ Connected to MQTT broker")
            
            # Subscribe to all topics
            client.subscribe(self.topic_add_timer)
            client.subscribe(self.topic_cancel_timer)
            client.subscribe(self.topic_list_timers)
            client.subscribe(self.topic_stop_timer)
            client.subscribe(self.topic_restart_timer)
            client.subscribe(self.topic_edit_timer)
            client.subscribe(self.topic_pause_timer)
            client.subscribe(self.topic_resume_timer)
            client.subscribe(self.topic_request_timers)
            client.subscribe(self.topic_timer_status_request)
            client.subscribe(self.topic_timer_status_update)
            
            
            client.subscribe(self.topic_add_alarm)
            client.subscribe(self.topic_delete_alarm)
            client.subscribe(self.topic_list_alarms)
            client.subscribe(self.topic_control_alarm)
            client.subscribe(self.topic_request_alarms)
            
            client.subscribe(self.topic_add_event)
            client.subscribe(self.topic_delete_event)
            client.subscribe(self.topic_list_events)
            client.subscribe(self.topic_control_event)
            client.subscribe(self.topic_request_events)
            
            logger.info("📡 Subscribed to all scheduler topics")
            self.start_schedule_checker()
            
        else:
            logger.error(f"❌ Connection failed with code: {rc}")

    def on_message(self, client, userdata, msg):
        try:
            topic = msg.topic
            payload = msg.payload.decode('utf-8')
        
            logger.info(f"📨 Received on {topic}: {payload[:100]}...")
            logger.info(f"🔍 ALL MESSAGES - Topic: {topic}, Payload: {payload}")
            
            # Timer topics
            if topic == self.topic_add_timer:
                self.add_timer(payload)
            elif topic == self.topic_cancel_timer:
                self.cancel_timer(payload)
            elif topic == self.topic_stop_timer:
                self.stop_timer(payload)
            elif topic == self.topic_restart_timer:
                self.restart_timer(payload)
            elif topic == self.topic_edit_timer:
                self.edit_timer(payload)
            elif topic == self.topic_pause_timer:
                self.pause_timer(payload)
            elif topic == self.topic_resume_timer:
                self.resume_timer(payload)
            elif topic == self.topic_request_timers:
                self.send_all_timers(payload)
            elif topic == self.topic_timer_status_request:
                self.send_timer_status(payload)
            
            # Alarm topics
            elif topic == self.topic_add_alarm:
                self.add_alarm(payload)
            elif topic == self.topic_delete_alarm:
                self.delete_alarm(payload)
            elif topic == self.topic_control_alarm:  # FIXED: Use the variable
                self.control_alarm(payload)
            elif topic == self.topic_request_alarms:
                self.send_all_alarms(payload)
            
            # Calendar topics
            elif topic == self.topic_add_event:
                self.add_event(payload)
            elif topic == self.topic_delete_event:
                self.delete_event(payload)
            elif topic == self.topic_control_event: 
                self.control_event(payload)
            elif topic == self.topic_request_events:
                self.send_all_events(payload)
                
            elif topic in [self.topic_list_timers, self.topic_list_alarms, self.topic_list_events]:
                self.list_all()
            
        except Exception as e:
            logger.error(f"💥 Error processing message: {e}")
    
    
    def list_all(self):
        logger.info("\n📋 COMBINED SCHEDULES:")
        logger.info(f"⏱️  Timers: {len(self.timers)}")
        for timer in self.timers:
            if timer['switch'] == 0:
                logger.info(f"   - {timer['label']}: ALL Switches -> {timer['action']} at {timer['end_time'].strftime('%H:%M:%S')}")
            else:
                logger.info(f"   - {timer['label']}: Switch {timer['switch']} -> {timer['action']} at {timer['end_time'].strftime('%H:%M:%S')}")
        
        logger.info(f"⏰  Alarms: {len(self.alarms)}")
        for alarm in self.alarms:
            if alarm['channel'] == 0:
                logger.info(f"   - ALL Switches: {alarm['hour']:02d}:{alarm['minute']:02d} - {alarm['action']}")
            else:
                logger.info(f"   - Switch {alarm['channel']}: {alarm['hour']:02d}:{alarm['minute']:02d} - {alarm['action']}")
        
        logger.info(f"📅 Events: {len(self.events)}")
        for event in self.events:
            if event['switch'] == 0:
                logger.info(f"   - {event['label']}: ALL Switches - {event['action']} at {event['datetime']}")
            else:
                logger.info(f"   - {event['label']}: Switch {event['switch']} - {event['action']} at {event['datetime']}")
        logger.info("")
    
    def start_schedule_checker(self):
        def schedule_check_loop():
            while True:
                try:
                    self.check_timers()
                    self.check_alarms()
                    self.check_events()
                    time.sleep(1)
                except Exception as e:
                    logger.error(f"Error in schedule checker: {e}")
                    time.sleep(5)
        
        thread = threading.Thread(target=schedule_check_loop, daemon=True)
        thread.start()
        logger.info("⏰ Combined schedule checker started")
    
    def start_mqtt(self, broker='broker.emqx.io', port=1883):
        try:
            logger.info(f"🚀 Connecting to MQTT broker: {broker}:{port}")
            self.client.connect(broker, port, 60)
            
            logger.info("\n" + "="*70)
            logger.info("🤖 COMBINED SCHEDULER - TIMER + ALARM + CALENDAR")
            logger.info("="*70)
            logger.info("📡 MQTT Topics:")
            logger.info(f"   Timer:    {self.topic_add_timer}")
            logger.info(f"   Alarm:    {self.topic_add_alarm}")
            logger.info(f"   Calendar: {self.topic_add_event}")

            logger.info(f"   Commands: {self.topic_switch_base}1-4")
            logger.info(f"   Status:   {self.topic_status}")
            logger.info("="*70)
            logger.info("🆕 NEW FEATURE: All Channels Support (switch = 0)")
            logger.info("   - Use switch: 0 for ALL switches")
            logger.info("   - Use switch: 1-4 for specific channels")
            logger.info("="*70 + "\n")
            
            # Start MQTT in background thread
            mqtt_thread = threading.Thread(target=self.mqtt_loop, daemon=True)
            mqtt_thread.start()
            
        except Exception as e:
            logger.error(f"💥 Failed to connect to MQTT: {e}")
    
    def mqtt_loop(self):
        """Run MQTT loop forever with error handling"""
        while True:
            try:
                self.client.loop_forever()
            except Exception as e:
                logger.error(f"MQTT loop error: {e}")
                time.sleep(5)
                # Try to reconnect
                try:
                    self.client.reconnect()
                except:
                    pass

# Flask routes for Render health checks
@app.route('/')
def home():
    return jsonify({
        "status": "online",
        "service": "Minte Smart Switch Scheduler",
        "endpoints": ["/health", "/status", "/mqtt", "/schedules"],
        "docs": {
            "timer": "Publish to 'philos/timer/add' with JSON: {'device_id':'MINTE-...','id':'unique','hours':0,'minutes':5,'seconds':0,'switch':0,'action':'ON','label':'Timer'}",
            "alarm": "Publish to 'smart/alarm/add' with JSON: {'device_id':'MINTE-...','channel':0,'hour':8,'minute':30,'action':'ON','days':[1,2,3,4,5]}",
            "calendar": "Publish to 'philos/calendar/add' with JSON: {'device_id':'MINTE-...','id':'unique','date':'2024-01-01','time':'08:00','switch':0,'action':'ON','repeatMode':'daily'}"
        },
        "new_features": {
            "all_channels": "Use switch/channel: 0 to control ALL switches simultaneously",
            "supported_values": "switch/channel: 0 (All), 1, 2, 3, 4"
        }
    })

@app.route('/health')
def health():
    return jsonify({
        "status": "healthy", 
        "timestamp": datetime.now().isoformat(),
        "utc_time": datetime.utcnow().isoformat(),
        "local_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })

@app.route('/status')
def status():
    scheduler = app.config.get('scheduler')
    if scheduler:
        return jsonify({
            "timers": len(scheduler.timers),
            "alarms": len(scheduler.alarms),
            "events": len(scheduler.events),
            "mqtt_connected": scheduler.client.is_connected() if hasattr(scheduler, 'client') else False,
            "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "server_timezone": "UTC (Render default)",
            "features": {
                "all_channels": "Supported (use switch=0)",
                "max_switches": 4,
                "supported_channels": [0, 1, 2, 3, 4]
            }
        })
    return jsonify({"error": "Scheduler not initialized"})

@app.route('/schedules')
def schedules():
    """Show all active schedules"""
    scheduler = app.config.get('scheduler')
    if scheduler:
        return jsonify({
            "timers": [
                {
                    "device_id": t["device_id"],
                    "id": t["id"],
                    "label": t["label"],
                    "ends_at": t["end_time"].strftime("%H:%M:%S") if isinstance(t["end_time"], datetime) else t["end_time"],
                    "switch": t["switch"],
                    "action": t["action"],
                    "target": "ALL Switches" if t["switch"] == 0 else f"Switch {t['switch']}"
                } for t in scheduler.timers
            ],
            "alarms": [
                {
                    "device_id": a["device_id"],
                    "id": a["id"],
                    "time": f"{a['hour']:02d}:{a['minute']:02d}",
                    "action": a["action"],
                    "target": "ALL Switches" if a["channel"] == 0 else f"Switch {a['channel']}",
                    "days": a["days"]
                    } for a in scheduler.alarms
            ],
            "events": [
                {
                    "device_id": e["device_id"],
                    "id": e["id"],
                    "label": e["label"],
                    "datetime": e["datetime"],
                    "action": e["action"],
                    "target": "ALL Switches" if e["switch"] == 0 else f"Switch {e['switch']}",
                    "repeat_mode": e["repeatMode"]
                } for e in scheduler.events
            ]
        })
    return jsonify({"error": "Scheduler not initialized"})

@app.route('/mqtt')
def mqtt_status():
    scheduler = app.config.get('scheduler')
    if scheduler and hasattr(scheduler, 'client'):
        return jsonify({
            "connected": scheduler.client.is_connected(),
            "broker": "broker.emqx.io:1883",
            "topics": [
                "philos/timer/add",
                "smart/alarm/add", 
                "philos/calendar/add",
                "smartSwitch/app/cmd1-4"
            ],
            "channel_support": {
                "all_channels": True,
                "description": "Use switch/channel: 0 for ALL switches, 1-4 for specific",
                "example": "{'switch': 0, 'action': 'ON'} for all switches"
            }
        })
    return jsonify({"error": "MQTT client not available"})

# Global scheduler instance
scheduler_instance = None

def main():
    global scheduler_instance
    
    try:
        # Initialize scheduler
        scheduler_instance = CombinedScheduler()
        
        # Store scheduler in Flask app config
        app.config['scheduler'] = scheduler_instance
        
        # Start MQTT in background with error handling
        mqtt_thread = threading.Thread(target=scheduler_instance.start_mqtt, daemon=True)
        mqtt_thread.start()
        
        # Give MQTT time to connect
        time.sleep(2)
        
        # Get port from Render environment or default
        port = int(os.environ.get("PORT", 8080))
        
        logger.info(f"🌐 Starting Flask server on port {port}")
        logger.info(f"🌍 Service URL: https://smartswitchcloud.onrender.com")
        logger.info(f"🕐 Server time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info("🎯 NEW: All Channels support activated (switch=0 for ALL switches)")
        
        # Start Flask server
        app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
        
    except Exception as e:
        logger.error(f"💥 Failed to start application: {e}")
        raise

if __name__ == "__main__":
    main()
    
    
