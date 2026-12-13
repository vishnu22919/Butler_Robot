"""Control panel for the butler: order / confirm / cancel buttons and live robot state."""
import threading
import tkinter as tk

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

HOME, KITCHEN = 'home', 'kitchen'
LISTS = ('orders', 'robot_orders', 'on_board')


class Panel(Node):

    def __init__(self):
        super().__init__('butler_panel', automatically_declare_parameters_from_overrides=True)
        places = self.get_parameters_by_prefix('locations')
        self.tables = sorted(name for name in places if name not in (HOME, KITCHEN))

        self.pubs = {topic: self.create_publisher(String, f'butler/{topic}', 10)
                     for topic in ('order', 'confirm', 'cancel')}

        # Latest values received from the butler (read by the GUI)
        self.status = 'waiting for butler...'
        self.lists = {name: '[]' for name in LISTS}
        self.create_subscription(String, 'butler/status', self.on_status, 10)
        for name in LISTS:
            self.create_subscription(String, f'butler/{name}',
                                     lambda msg, n=name: self.lists.update({n: msg.data}), 10)

    def on_status(self, msg):
        self.status = msg.data

    def send(self, topic, data):
        self.pubs[topic].publish(String(data=data))
        self.get_logger().info(f'sent {topic}: {data}')

class PanelWindow:

    def __init__(self, node):
        self.node = node
        self.root = tk.Tk()
        self.root.title('Butler control panel')

        # --- order: tick tables, then press the button ---
        frame = self.section('Order')
        self.picks = {t: tk.BooleanVar() for t in node.tables}
        for t in node.tables:
            tk.Checkbutton(frame, text=t, variable=self.picks[t]).pack(side='left')
        tk.Button(frame, text='Place order', command=self.place_order).pack(side='right')

        # --- confirm: answers whoever the robot is waiting for ---
        frame = self.section('Confirm')
        tk.Button(frame, text='YES', bg='#8fd19e', width=12,
                  command=lambda: node.send('confirm', 'yes')).pack(side='left', expand=True)
        tk.Button(frame, text='NO', bg='#f1a3a3', width=12,
                  command=lambda: node.send('confirm', 'no')).pack(side='left', expand=True)

        # --- cancel: one button per table ---
        frame = self.section('Cancel')
        for t in node.tables:
            tk.Button(frame, text=t, command=lambda t=t: node.send('cancel', t)).pack(side='left')

        # --- live robot state ---
        frame = self.section('Robot')
        self.status_var = tk.StringVar()
        tk.Label(frame, textvariable=self.status_var, font=('TkDefaultFont', 11, 'bold'),
                 anchor='w').pack(fill='x')
        self.list_vars = {name: tk.StringVar() for name in LISTS}
        for name in LISTS:
            tk.Label(frame, textvariable=self.list_vars[name], anchor='w').pack(fill='x')

        self.refresh()

    def section(self, title):
        frame = tk.LabelFrame(self.root, text=title, padx=8, pady=6)
        frame.pack(fill='x', padx=8, pady=4)
        return frame

    def place_order(self):
        chosen = [t for t, picked in self.picks.items() if picked.get()]
        if chosen:
            self.node.send('order', ','.join(chosen))
        for picked in self.picks.values():
            picked.set(False)

    def refresh(self):
        """Copy the latest ROS data into the labels, 10 times a second."""
        self.status_var.set(self.node.status)
        for name in LISTS:
            self.list_vars[name].set(f'{name}: {self.node.lists[name]}')
        self.root.after(100, self.refresh)
def main():
    rclpy.init()
    node = Panel()
    # ROS callbacks run in a background thread; Tkinter must own the main thread
    threading.Thread(target=rclpy.spin, args=(node,), daemon=True).start()
    PanelWindow(node).root.mainloop()
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()