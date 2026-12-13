"""Café butler: order -> kitchen -> tables -> home, with confirmations, timeouts and cancels."""
import math

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

HOME, KITCHEN = 'home', 'kitchen'


class Butler(Node):

    def __init__(self):
        super().__init__('butler', automatically_declare_parameters_from_overrides=True)
        self.locations = {name: p.value
                          for name, p in self.get_parameters_by_prefix('locations').items()}
        self.timeout = self.param('confirm_timeout', 10.0)
        self.order_wait = self.param('order_wait', 10.0)
        self.need_confirm = self.param('require_confirmation', True)

        self.nav = ActionClient(self, NavigateToPose, 'navigate_to_pose')
        self.status_pub = self.create_publisher(String, 'butler/status', 10)
        self.list_pubs = {name: self.create_publisher(String, f'butler/{name}', 10)
                          for name in ('orders', 'robot_orders', 'on_board')}
        self.create_subscription(String, 'butler/order', self.on_order, 10)
        self.create_subscription(String, 'butler/confirm', self.on_confirm, 10)
        self.create_subscription(String, 'butler/cancel', self.on_cancel, 10)

        self.orders = []         # orders waiting at home for the next trip
        self.robot_orders = []   # tables still to visit on this trip
        self.on_board = set()    # tables whose food the robot is carrying
        self.state = 'idle'      # idle | moving | waiting
        self.place = HOME        # where the robot is going / waiting
        self.purpose = 'home'    # pickup | deliver | return | home
        self.goal_id = 0
        self.timer = None

    def param(self, name, default):
        if not self.has_parameter(name):
            self.declare_parameter(name, default)
        return self.get_parameter(name).value

    def report(self, text):
        self.get_logger().info(text)
        self.status_pub.publish(String(data=text))
        self.list_pubs['orders'].publish(String(data=str(self.orders)))
        self.list_pubs['robot_orders'].publish(String(data=str(self.robot_orders)))
        self.list_pubs['on_board'].publish(String(data=str(sorted(self.on_board))))

    # ---------------- inputs ----------------
    def on_order(self, msg):
        tables = [t.strip() for t in msg.data.split(',') if t.strip()]
        bad = [t for t in tables if t not in self.locations or t in (HOME, KITCHEN)]
        if bad:
            self.get_logger().warn(f'unknown tables ignored: {bad}')
        new = [t for t in dict.fromkeys(tables) if t not in bad and t not in self.orders]
        if not new:
            return
        self.orders += new
        self.report(f'orders waiting: {self.orders}')
        if self.state == 'idle' and self.timer is None:     # at home: collect orders, then go
            self.report(f'leaving in {self.order_wait:.0f}s')
            self.start_timer(self.order_wait, self.start_trip)

    def on_confirm(self, msg):
        answer = msg.data.strip().lower()
        if self.state != 'waiting' or answer not in ('yes', 'no'):
            self.get_logger().warn(f'confirmation "{msg.data}" ignored')
        elif answer == 'yes':
            self.confirmed()
        else:
            self.not_confirmed(f'{self.place} said no')

    def on_cancel(self, msg):
        table = msg.data.strip()
        if table in self.orders:                             # not started yet
            self.orders.remove(table)
            self.report(f'{table} cancelled before the trip')
        elif table in self.robot_orders:                     # later on this trip: skip it
            self.robot_orders.remove(table)
            self.report(f'{table} cancelled, skipping it')
            if self.purpose == 'pickup' and not self.robot_orders:
                self.report('all orders cancelled before pickup')
                self.go(HOME, 'home')
        elif self.purpose == 'deliver' and self.place == table:   # heading there now
            self.report(f'{table} cancelled on the way, moving on')
            self.next_table()
        else:
            self.get_logger().warn(f'nothing to cancel for "{table}"')
    # ---------------- trip logic ----------------
    def start_trip(self):
        self.stop_timer()
        self.robot_orders, self.orders, self.on_board = self.orders, [], set()
        self.report(f'new trip for {self.robot_orders}')
        self.go(KITCHEN, 'pickup')

    def arrived(self):
        if self.purpose in ('pickup', 'deliver'):
            if self.need_confirm:
                self.state = 'waiting'
                self.report(f'at {self.place}, waiting {self.timeout:.0f}s for confirmation')
                self.start_timer(self.timeout, lambda: self.not_confirmed('timeout'))
            else:
                self.confirmed()
        elif self.purpose == 'return':
            self.report('food returned to kitchen')
            self.on_board.clear()
            self.go(HOME, 'home')
        else:
            self.state = 'idle'
            self.report('at home, idle')
            if self.orders:                                  # ordered during the trip
                self.report(f'leaving in {self.order_wait:.0f}s')
                self.start_timer(self.order_wait, self.start_trip)

    def confirmed(self):
        self.stop_timer()
        if self.purpose == 'pickup':
            self.on_board = set(self.robot_orders)
            self.report(f'food loaded for {self.robot_orders}')
        else:
            self.on_board.discard(self.place)
            self.report(f'delivered to {self.place}')
        self.next_table()

    def not_confirmed(self, reason):
        self.stop_timer()
        self.report(f'no confirmation at {self.place} ({reason})')
        if self.purpose == 'pickup':
            self.robot_orders = []
            self.go(HOME, 'home')
        else:
            self.next_table()

    def next_table(self):
        if self.robot_orders:
            self.go(self.robot_orders.pop(0), 'deliver')
        elif self.on_board:
            self.report(f'undelivered food for {sorted(self.on_board)}, returning it')
            self.go(KITCHEN, 'return')
        else:
            self.go(HOME, 'home')

    # ---------------- timer ----------------
    def start_timer(self, seconds, callback):
        self.stop_timer()
        self.timer = self.create_timer(seconds, callback)

    def stop_timer(self):
        if self.timer:
            self.timer.cancel()
            self.destroy_timer(self.timer)
            self.timer = None
    # ---------------- navigation ----------------
    def go(self, place, purpose):
        self.stop_timer()
        self.state, self.place, self.purpose = 'moving', place, purpose
        self.report(f'{purpose}: heading to {place}')
        self.goal_id += 1
        goal_id = self.goal_id
        goal = NavigateToPose.Goal()
        goal.pose = self.make_pose(*self.locations[place])
        # A new goal pre-empts any goal Nav2 is still running
        self.nav.send_goal_async(goal).add_done_callback(
            lambda f: self.on_goal_response(f, goal_id))

    def on_goal_response(self, future, goal_id):
        handle = future.result()
        if not handle.accepted:
            self.get_logger().error(f'Nav2 rejected goal to {self.place}')
            return
        handle.get_result_async().add_done_callback(lambda f: self.on_result(f, goal_id))

    def on_result(self, future, goal_id):
        if goal_id != self.goal_id:          # result of an old, replaced goal
            return
        if future.result().status == GoalStatus.STATUS_SUCCEEDED:
            self.arrived()
        else:
            self.get_logger().error(f'could not reach {self.place}, retrying')
            self.go(self.place, self.purpose)

    def make_pose(self, x, y, yaw):
        pose = PoseStamped()
        pose.header.frame_id = 'map'
        pose.header.stamp = self.get_clock().now().to_msg()
        pose.pose.position.x = float(x)
        pose.pose.position.y = float(y)
        pose.pose.orientation.z = math.sin(yaw / 2)
        pose.pose.orientation.w = math.cos(yaw / 2)
        return pose


def main():
    rclpy.init()
    node = Butler()
    node.get_logger().info('waiting for Nav2...')
    node.nav.wait_for_server()
    node.report(f'ready, places: {list(node.locations)}')
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()