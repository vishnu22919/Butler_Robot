import math
import sys

import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose


def make_pose(node, x, y, yaw):
    """Turn (x, y, yaw) into a PoseStamped on the map."""
    pose = PoseStamped()
    pose.header.frame_id = 'map'
    pose.header.stamp = node.get_clock().now().to_msg()
    pose.pose.position.x = x
    pose.pose.position.y = y
    # ROS stores rotation as a quaternion; for a turn about z only:
    pose.pose.orientation.z = math.sin(yaw / 2)
    pose.pose.orientation.w = math.cos(yaw / 2)
    return pose


class GoTo(Node):
    def __init__(self):
        # Accept every parameter from the YAML without declaring each by name
        super().__init__('go_to', automatically_declare_parameters_from_overrides=True)
        # -> {'home': [0.3, 2.4, 0.0], 'kitchen': [...], ...}
        self.locations = {name: p.value
                          for name, p in self.get_parameters_by_prefix('locations').items()}
        # Action client: (node, action type, action server name)
        self.nav = ActionClient(self, NavigateToPose, 'navigate_to_pose')

    def go(self, name):
        if name not in self.locations:
            self.get_logger().error(f'Unknown place "{name}". Known: {list(self.locations)}')
            return

        self.get_logger().info('Waiting for Nav2...')
        self.nav.wait_for_server()

        goal = NavigateToPose.Goal()
        goal.pose = make_pose(self, *self.locations[name])   # * unpacks [x, y, yaw]

        # 1) send the goal; on_feedback runs repeatedly while driving
        future = self.nav.send_goal_async(goal, feedback_callback=self.on_feedback)
        rclpy.spin_until_future_complete(self, future)
        handle = future.result()
        if not handle.accepted:
            self.get_logger().error('Goal rejected - is Nav2 active?')
            return
        self.get_logger().info(f'Driving to {name}...')

        # 2) wait for the final result
        result_future = handle.get_result_async()
        rclpy.spin_until_future_complete(self, result_future)
        status = result_future.result().status    # 4 = SUCCEEDED, 5 = CANCELED, 6 = ABORTED
        self.get_logger().info(f'{name}: arrived' if status == 4 else f'{name}: failed (status {status})')

    def on_feedback(self, msg):
        self.get_logger().info(f'{msg.feedback.distance_remaining:.2f} m to go',
                               throttle_duration_sec=1.0)


def main():
    rclpy.init()
    node = GoTo()
    node.go(sys.argv[1] if len(sys.argv) > 1 else 'kitchen')
    node.destroy_node()
    rclpy.shutdown()