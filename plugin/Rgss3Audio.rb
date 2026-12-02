# encoding: UTF-8
# Observe the public RGSS3 Audio API without changing its arguments or return values.
unless defined?(DglabRgss3Audio)
  module DglabRgss3Audio
    TRACE = '.dglab-rgss3/audio.tsv'
    @playing = {}
    @serial = 0
    @next_tick = 0
    @session = [Time.now.to_f, Process.pid].join('-')

    def self.open_trace
      @trace = File.open(TRACE, 'wb')
      @trace.sync = true
      @trace.write("DGLABRGSS3\t#{@session}\n")
    rescue StandardError
      nil
    end

    def self.write(*columns)
      @trace.write(columns.join("\t") + "\n") if @trace
    rescue StandardError
      nil
    end

    def self.close_trace
      write('quit')
      @trace.close if @trace
    rescue StandardError
      nil
    end

    def self.started(kind, args)
      @serial += 1
      filename = args[0].to_s.unpack('H*')[0]
      @playing[kind] = @serial if kind == 'bgm' || kind == 'bgs'
      write('play', kind, @serial, filename, (args[2] || 100).to_i, (args[3] || 0).to_i)
    rescue StandardError
      nil
    end

    def self.stopped(kind)
      @playing.delete(kind)
      write('stop', kind)
    end

    def self.fade(kind, milliseconds)
      write('fade', kind, milliseconds.to_i)
    rescue StandardError
      nil
    end

    def self.tick
      now = Time.now.to_f
      return unless now >= @next_tick
      @next_tick = now + 0.075
      @playing.each do |kind, serial|
        write('pos', kind, serial, Audio.send(kind + '_pos')) if Audio.respond_to?(kind + '_pos')
      end
    rescue StandardError
      nil
    end
  end

  DglabRgss3Audio.open_trace
  at_exit { DglabRgss3Audio.close_trace }

  class << Audio
    %w(bgm bgs me se).each do |kind|
      %w(play stop fade).each do |action|
        method = kind + '_' + action
        next unless method_defined?(method)
        original = 'dglab_rgss3_' + method
        alias_method original, method
        define_method(method) do |*args|
          result = send(original, *args)
          case action
          when 'play' then DglabRgss3Audio.started(kind, args)
          when 'stop' then DglabRgss3Audio.stopped(kind)
          when 'fade' then DglabRgss3Audio.fade(kind, args[0])
          end
          result
        end
      end
    end
  end

  class << Graphics
    alias_method :dglab_rgss3_update, :update

    def update(*args)
      result = dglab_rgss3_update(*args)
      DglabRgss3Audio.tick
      result
    end
  end
end
