#!/usr/bin/env python3
"""
Script to configure passwordless sudo on the remote server
"""

import asyncio
import asyncssh
import os
import sys


class SudoConfigurator:
    def __init__(self, host, username, private_key_path):
        self.host = host
        self.username = username
        self.private_key_path = private_key_path

    async def connect(self):
        """Establish SSH connection"""
        try:
            conn = await asyncssh.connect(
                host=self.host,
                username=self.username,
                client_keys=[self.private_key_path],
                known_hosts=None
            )
            print(f"✅ Connected to {self.host}")
            return conn
        except Exception as e:
            print(f"❌ Connection failed: {e}")
            return None

    async def configure_passwordless_sudo(self):
        """Configure passwordless sudo for the user"""
        conn = await self.connect()
        if not conn:
            return False

        try:
            # Check if user already has passwordless sudo
            print("🔍 Checking current sudo configuration...")
            check_cmd = "sudo -n true 2>/dev/null && echo 'PASSWORDLESS' || echo 'PASSWORD_REQUIRED'"
            result = await conn.run(check_cmd)

            if 'PASSWORDLESS' in result.stdout:
                print("✅ Passwordless sudo is already configured!")
                return True

            print("🔧 Configuring passwordless sudo...")

            # Method 1: Add to sudoers.d directory (safer)
            sudoers_content = f"{self.username} ALL=(ALL) NOPASSWD: ALL"
            temp_file = f"/tmp/{self.username}_sudoers"

            # Create temporary sudoers file
            create_file_cmd = f'echo "{sudoers_content}" | sudo tee {temp_file}'
            await conn.run(create_file_cmd)

            # Copy to sudoers.d with proper permissions
            copy_cmd = f"sudo cp {temp_file} /etc/sudoers.d/90-{self.username}-nopasswd"
            await conn.run(copy_cmd)

            # Set proper permissions
            perm_cmd = "sudo chmod 440 /etc/sudoers.d/90-{}-nopasswd".format(self.username)
            await conn.run(perm_cmd)

            # Clean up temp file
            await conn.run(f"sudo rm -f {temp_file}")

            # Verify the configuration
            verify_cmd = "sudo -n true && echo 'SUCCESS' || echo 'FAILED'"
            verify_result = await conn.run(verify_cmd)

            if 'SUCCESS' in verify_result.stdout:
                print("✅ Passwordless sudo configured successfully!")
                return True
            else:
                print("❌ Failed to configure passwordless sudo")
                return False

        except Exception as e:
            print(f"❌ Error configuring sudo: {e}")
            return False
        finally:
            conn.close()


async def main():
    config = {
        'host': '192.168.1.51',
        'username': 'fred',
        'private_key': os.path.expanduser('~/.ssh/id_ed25519')
    }

    configurator = SudoConfigurator(
        host=config['host'],
        username=config['username'],
        private_key_path=config['private_key']
    )

    print("🔄 Configuring passwordless sudo on remote server...")
    success = await configurator.configure_passwordless_sudo()

    if success:
        print("🎉 Sudo configuration completed!")
    else:
        print("💥 Sudo configuration failed!")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())