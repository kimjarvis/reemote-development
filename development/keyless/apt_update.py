#!/usr/bin/env python3
"""
Enhanced version with better error handling and additional features
"""

import asyncio
import asyncssh
import os
import sys
from typing import Optional, Tuple

class EnhancedRemoteManager:
    def __init__(self, host: str, username: str, private_key_path: str):
        self.host = host
        self.username = username
        self.private_key_path = private_key_path
        self.connection: Optional[asyncssh.SSHClientConnection] = None
    
    async def connect(self) -> bool:
        """Establish SSH connection with better error handling"""
        try:
            self.connection = await asyncssh.connect(
                host=self.host,
                username=self.username,
                client_keys=[self.private_key_path],
                known_hosts=None,
                connect_timeout=30
            )
            print(f"✅ Connected to {self.host} as {self.username}")
            return True
            
        except asyncssh.PermissionDenied:
            print("❌ Permission denied. Check your SSH key configuration.")
            return False
        except asyncssh.ConnectionLost:
            print("❌ Connection lost. Check network connectivity.")
            return False
        except Exception as e:
            print(f"❌ Connection failed: {e}")
            return False
    
    async def run_sudo_command(self, command: str) -> Tuple[bool, str, str]:
        """Run a command with sudo privileges"""
        if not self.connection:
            if not await self.connect():
                return False, "", "Connection failed"
        
        try:
            # For sudo without password, the user must be configured in sudoers with NOPASSWD
            full_command = f'sudo {command}'
            
            print(f"🔧 Executing: {full_command}")
            result = await self.connection.run(full_command)
            
            return (
                result.exit_status == 0,
                result.stdout or "",
                result.stderr or ""
            )
            
        except Exception as e:
            return False, "", str(e)
    
    async def check_sudo_access(self) -> bool:
        """Check if user has passwordless sudo access"""
        success, stdout, stderr = await self.run_sudo_command("echo 'Sudo test successful'")
        
        if success:
            print("✅ Passwordless sudo access confirmed")
            return True
        else:
            print("❌ Passwordless sudo access failed")
            print(f"Error: {stderr}")
            return False
    
    async def perform_apt_operations(self):
        """Perform complete apt update operation"""
        print(f"🔄 Starting apt operations on {self.host}")
        
        # Step 1: Check connection
        if not await self.connect():
            return False
        
        # Step 2: Verify sudo access
        if not await self.check_sudo_access():
            print("💡 Tip: Ensure user 'fred' is in sudoers with NOPASSWD option")
            return False
        
        # Step 3: Perform apt update
        print("📥 Updating package lists...")
        success, stdout, stderr = await self.run_sudo_command("apt update")
        
        if success:
            print("✅ apt update completed successfully")
            # Print relevant output
            for line in stdout.split('\n'):
                if 'packages can be upgraded' in line or 'up to date' in line:
                    print(f"📊 {line}")
            return True
        else:
            print("❌ apt update failed")
            if stderr:
                print(f"Error: {stderr}")
            return False
    
    async def close(self):
        """Close the connection"""
        if self.connection:
            self.connection.close()
            self.connection = None

async def main():
    # Configuration
    config = {
        'host': '192.168.1.51',
        'username': 'fred',
        'private_key': os.path.expanduser('~/.ssh/id_ed25519')
    }
    
    # Validate configuration
    if not os.path.exists(config['private_key']):
        print(f"❌ Private key not found: {config['private_key']}")
        print("\nPlease generate SSH keys first:")
        print("ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N \"\"")
        print("\nThen copy the public key to the server:")
        print(f"ssh-copy-id -i ~/.ssh/id_ed25519.pub {config['username']}@{config['host']}")
        sys.exit(1)
    
    # Create manager and perform operations
    manager = EnhancedRemoteManager(
        host=config['host'],
        username=config['username'],
        private_key_path=config['private_key']
    )
    
    try:
        success = await manager.perform_apt_operations()
        
        if success:
            print("\n🎉 All operations completed successfully!")
        else:
            print("\n💥 Operations failed!")
            sys.exit(1)
            
    finally:
        await manager.close()

if __name__ == "__main__":
    # Check and install asyncssh if needed
    try:
        import asyncssh
    except ImportError:
        print("Installing asyncssh package...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "asyncssh"])
    
    # Run the application
    asyncio.run(main())